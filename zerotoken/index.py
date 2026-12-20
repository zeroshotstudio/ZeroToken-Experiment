"""One private cache per checkout. A rebuild never deletes archived output."""
import json
import os
import re
import sqlite3
import time
import subprocess
from pathlib import Path

from .repository import (APP_ID, digest, git, info, inventory, matches, read_checked,
                         sections, settings)

SCHEMA = [
    "CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT)",
    """CREATE TABLE files(id INTEGER PRIMARY KEY, path TEXT UNIQUE, filename TEXT,
    terms TEXT, ext TEXT, size INTEGER, mtime INTEGER, is_doc INTEGER, sha TEXT)""",
    """CREATE TABLE docs(id INTEGER PRIMARY KEY, file_id INTEGER REFERENCES files(id)
    ON DELETE CASCADE, path TEXT, n INTEGER, heading TEXT, trail TEXT, level INTEGER,
    start INTEGER, end INTEGER, body TEXT, UNIQUE(file_id,n))""",
    """CREATE TABLE logs(id INTEGER PRIMARY KEY AUTOINCREMENT, ref TEXT,
    body TEXT, size INTEGER, created TEXT DEFAULT CURRENT_TIMESTAMP)"""
]
FTS = {"files": "path,filename,terms", "docs": "path,heading,trail,body", "logs": "ref,body"}


def create(db):
    for sql in SCHEMA:
        db.execute(sql)
    for t, cols in FTS.items():
        db.execute(f"""CREATE VIRTUAL TABLE {t}_fts USING fts5({cols},content='{t}',
                      content_rowid='id', tokenize="unicode61 tokenchars '_'")""")
        new = ",".join("new." + x for x in cols.split(","))
        old = ",".join("old." + x for x in cols.split(","))
        add = f"INSERT INTO {t}_fts(rowid,{cols}) VALUES(new.id,{new});"
        remove = f"INSERT INTO {t}_fts({t}_fts,rowid,{cols}) VALUES('delete',old.id,{old});"
        for op, query in [("insert", add), ("delete", remove), ("update of " + cols, remove + add)]:
            db.execute(f"CREATE TRIGGER {t}_{op[:3]} AFTER {op} ON {t} BEGIN {query} END")
    db.execute(f"PRAGMA application_id={APP_ID}")
    db.execute("PRAGMA user_version=1")


def query(text):
    if len(text) > 512:
        raise ValueError("query too long")
    terms = []
    for phrase, prefix, word in re.findall(r'"([^"]+)"(\*?)|([^"\s]+)', text):
        tokens = re.findall(r"\w+", phrase or word)
        if tokens:
            terms.append('"' + " ".join(tokens) + '"' + ("*" if prefix or word.endswith("*") else ""))
    if not terms:
        raise ValueError("no searchable terms")
    return " AND ".join(terms)


def page(body, offset, maximum):
    if offset < 0 or offset > len(body):
        raise ValueError("offset outside content")
    content = body[offset:offset+max(1, min(32000, maximum))]
    stop = offset + len(content)
    return dict(content=content, total_chars=len(body), returned_chars=len(content),
                offset=offset, truncated=stop < len(body), next_offset=stop if stop < len(body) else None)


def cache(root):
    base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / "zerotoken" / digest(str(root).encode())[:24]


class Index:
    def __init__(self, root, path=None, readonly=False):
        self.root = root
        self.c = settings(root)
        self.key = digest(json.dumps(self.c, sort_keys=True).encode())
        self.path = Path(path or os.getenv("DOC_INDEX_DB") or cache(root) / "index.sqlite").absolute()
        if self.path.is_symlink():
            raise ValueError("symlink database")
        if self.path.parent.is_symlink():
            raise ValueError("symlink cache directory")
        self.path = self.path.resolve()
        if self.path.is_relative_to(root):
            raise ValueError("use a non-symlink cache outside the worktree")
        self.ro = readonly or (self.path.exists() and
                 (not os.access(self.path, os.W_OK) or not os.access(self.path.parent, os.W_OK)))
        if not self.ro:
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            if not self.path.exists():
                self.path.touch(mode=0o600, exist_ok=True)
        self.db = db = sqlite3.connect(self.path.as_uri() + ("?mode=ro" if self.ro else "?mode=rw"),
                                        uri=True, timeout=3)
        db.row_factory = sqlite3.Row
        db.create_function("globmatch", 2, matches)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA busy_timeout=3000")
        with db:
            if not self.ro:
                db.execute("BEGIN IMMEDIATE")
            ident = db.execute("PRAGMA application_id").fetchone()[0]
            if not self.ro and not ident and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
                create(db)
                self.put("root", str(root))
            elif ident != APP_ID or db.execute("PRAGMA user_version").fetchone()[0] != 1:
                raise ValueError("foreign or incompatible database")
            if self.meta("root") != str(root):
                raise ValueError("different worktree")
        if not self.ro:
            if sqlite3.sqlite_version_info >= (3,51,3) and os.getenv("ZEROTOKEN_JOURNAL","wal") == "wal":
                db.execute("PRAGMA journal_mode=WAL")
            else:
                db.execute("PRAGMA journal_mode=DELETE")
            db.execute("PRAGMA synchronous=NORMAL")

    def meta(self, key):
        row = self.db.execute("SELECT v FROM meta WHERE k=?", (key,)).fetchone()
        return row[0] if row else ""

    def put(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))

    def revision(self):
        if not (self.root/".git").exists():
            return ""
        try:
            return git(self.root,"rev-parse","--verify","HEAD").decode().strip()
        except subprocess.CalledProcessError:
            return "unborn"

    def sync(self, full=False, verify=False, auto=False):
        if self.ro:
            raise ValueError("read-only cache")
        start = time.monotonic()
        db = self.db
        with db:
            db.execute("BEGIN IMMEDIATE")
            age = time.time_ns() - int(self.meta("time") or 0)
            revision = self.revision()
            changed = self.key != self.meta("config")
            if auto and not changed and revision == self.meta("head") and 0 <= age < 1500000000:
                return {"cooldown": True}
            before = {r["path"]:r for r in db.execute("SELECT * FROM files")}
            if full or changed:
                db.execute("DELETE FROM files")
            seen = set()
            indexed = unchanged = skipped = removed = 0
            for name in inventory(self.root, self.c):
                item = info(self.root, name, self.c)
                if not item:
                    skipped += 1
                    continue
                p, st, doc = item
                seen.add(name)
                old = None if full or changed else before.get(name)
                size, mtime = st.st_size, st.st_mtime_ns
                if old and (size, mtime) == (old["size"], old["mtime"]) and not (doc and verify):
                    unchanged += old["is_doc"]
                    continue
                sha = None
                if doc:
                    data = read_checked(p, st)
                    try:
                        body = data.decode("utf8")
                        if "\x00" not in body:
                            sha = digest(data)
                    except UnicodeDecodeError:
                        pass
                    if not sha:
                        skipped += 1
                if old and old["sha"] == sha:
                    db.execute("UPDATE files SET mtime=?,size=? WHERE id=?", (mtime,size,old["id"]))
                    unchanged += bool(sha)
                    continue
                if old:
                    db.execute("DELETE FROM files WHERE id=?", (old["id"],))
                    removed += bool(old["sha"] and not sha)
                terms = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name.replace("_", " "))
                fid = db.execute("INSERT INTO files VALUES(NULL,?,?,?,?,?,?,?,?)",
                                 (name,p.name,terms,p.suffix.lower(),size,mtime,int(bool(sha)),sha)).lastrowid
                if sha:
                    db.executemany("INSERT INTO docs VALUES(NULL,?,?,?,?,?,?,?,?,?)",
                                   ((fid,name,*part) for part in sections(name, body)))
                    indexed += 1
            for name in before.keys() - seen:
                removed += before[name]["is_doc"]
                db.execute("DELETE FROM files WHERE path=?", (name,))
            if full:
                for t in FTS:
                    db.execute(f"INSERT INTO {t}_fts({t}_fts) VALUES('rebuild')")
            self.put("config", self.key)
            self.put("head", revision)
            self.put("time", time.time_ns())
        return dict(repo_files_total=len(seen), docs_indexed=indexed, docs_unchanged=unchanged,
                    docs_removed=removed, skipped=skipped, elapsed_ms=round((time.monotonic()-start)*1000,2))

    def ready(self, no_sync=False):
        if not self.ro and not no_sync:
            self.sync(auto=True)
        if self.meta("config") != self.key:
            raise ValueError("configuration changed or index missing, run sync")

    def brief(self):
        counts = {t:self.db.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in FTS}
        counts["doc_files"] = self.db.execute("SELECT count(*) FROM files WHERE is_doc=1").fetchone()[0]
        dirs = self.db.execute("""SELECT substr(path,1,instr(path,'/')-1) AS dir,count(*) AS files
                  FROM files WHERE instr(path,'/')>0 GROUP BY dir ORDER BY files DESC,dir LIMIT 8""")
        return {"project": self.root.name, "counts": counts, "top_dirs": [dict(x) for x in dirs],
                "profile":self.c["profile"], "last_sync_ns":int(self.meta("time") or 0),
                "read_only":self.ro}

    def files(self, q="", glob="*", ext="", limit=25):
        q = re.sub(r":\d+$", "", q.strip())
        sql = "SELECT f.path,f.size AS byte_size,f.is_doc FROM files f "
        if q:
            sql += "JOIN files_fts ON f.id=files_fts.rowid "
        sql += "WHERE globmatch(f.path,?) AND (?='' OR f.ext=?) "
        args = [glob,ext.lower(),ext.lower()]
        if q:
            sql += """AND files_fts MATCH ? ORDER BY f.path=? DESC,f.filename=? DESC,
                      bm25(files_fts,5,8,2),f.path"""
            args.extend((query(q),q,q))
        else:
            sql += " ORDER BY f.path"
        return bounded(self.db.execute(sql+" LIMIT ?", (*args,limit+1)),limit)

    def tree(self, prefix="", depth=2, limit=100):
        if prefix.startswith("/") or ".." in prefix.split("/"):
            raise ValueError("invalid prefix")
        prefix = prefix.rstrip("/") + "/" if prefix else ""
        entries = {}
        for path, size, doc in self.db.execute("SELECT path,size,is_doc FROM files ORDER BY path"):
            if not path.startswith(prefix):
                continue
            parts = path[len(prefix):].split("/")
            for i in range(1,min(max(1,depth),len(parts))+1):
                key = prefix + "/".join(parts[:i])
                if key not in entries and len(entries) >= limit:
                    return self._tree_limited(entries)
                if i == len(parts):
                    entries[key] = dict(path=key,kind="file",byte_size=size)
                else:
                    d = entries.setdefault(key,dict(path=key,kind="dir",file_count=0,doc_count=0))
                    d["file_count"] += 1
                    d["doc_count"] += doc
        return dict(entries=list(entries.values()),truncated=False)

    def _tree_limited(self, entries):
        for d in entries.values():
            if d["kind"] == "dir":
                p = d["path"]+"/"
                d["file_count"], d["doc_count"] = self.db.execute(
                    "SELECT count(*),sum(is_doc) FROM files WHERE substr(path,1,?)=?",
                    (len(p),p)).fetchone()
        return dict(entries=list(entries.values()),truncated=True)

    def document(self, path, sha=None):
        row = self.db.execute("SELECT * FROM files WHERE path=? AND is_doc", (path,)).fetchone()
        item = info(self.root, path, self.c)
        if not row or not item or not item[2]:
            raise ValueError("document unavailable")
        if sha and (row["sha"] != sha or digest(read_checked(*item[:2])) != sha):
            raise ValueError("hash mismatch, run sync --verify and retrieve again")
        return row["sha"]

    def search(self, q, glob="*", limit=8, literal=False, around=None):
        qsql = """SELECT d.*,f.sha,bm25(docs_fts,10,8,5,1) score,
                  snippet(docs_fts,3,'','','…',24) excerpt FROM docs_fts
                  JOIN docs d ON d.id=docs_fts.rowid JOIN files f ON f.id=d.file_id
                  WHERE docs_fts MATCH ? AND globmatch(d.path,?)
                  ORDER BY score,d.path,d.n"""
        rows = []
        for r in self.db.execute(qsql,(query(q),glob)):
            pos = r["body"].find(q)
            if literal and pos < 0 and q not in r["path"] and q not in r["trail"]:
                continue
            if not info(self.root,r["path"],self.c):
                continue
            hit = summary(r) | dict(score=r["score"],snippet=r["excerpt"][:480],file_sha256=r["sha"])
            if around is not None and pos >= 0:
                ln = r["body"].count("\n",0,pos)
                lines = r["body"].splitlines()
                radius = min(5,max(0,around))
                lo, hi = max(0,ln-radius),min(len(lines),ln+radius+1)
                hit.update(match_line=r["start"]+ln,context_start=r["start"]+lo,
                           context=[window(s,q) for s in lines[lo:hi]],
                           clipped=any(len(s)>1600 for s in lines[lo:hi]))
            rows.append(hit)
            if len(rows)>limit:
                break
        return bounded(rows,limit)

    def compact(self, q, glob="*", limit=8, around=0):
        """One literal hit per source line, in file order within each ranked section."""
        hits = self.search(q,glob,limit,True)
        rows = []
        radius = max(0,min(around,5))
        for hit in hits["matches"]:
            path = hit["path"]
            n = hit["section_index"]
            body = self.db.execute("SELECT body FROM docs WHERE path=? AND n=?", (path,n)).fetchone()[0]
            lines = body.splitlines()
            for j,line in enumerate(lines):
                if q not in line:
                    continue
                if len(rows) == limit:
                    return dict(matches=rows,truncated=True)
                lo,hi = max(0,j-radius),min(len(lines),j+radius+1)
                excerpt = [window(x,q) for x in lines[lo:hi]]
                d = dict(path=path,line=hit["start_line"]+j,section=n,
                         text=excerpt if radius else excerpt[0])
                if radius:
                    d["context_start"]=hit["start_line"]+lo
                if any(len(x)>1600 for x in lines[lo:hi]):
                    d["clipped"]=True
                rows.append(d)
        return dict(matches=rows,truncated=hits["truncated"])

    def toc(self, path, max_level=3, limit=100, offset=0, recent=False):
        sha = self.document(path)
        reverse = recent and self.c["ledger_order"]=="last"
        sql = "SELECT *,length(body) chars FROM docs WHERE path=? AND level<=? ORDER BY n "
        sql += ("DESC" if reverse else "ASC")+" LIMIT ? OFFSET ?"
        result = []
        for r in self.db.execute(sql,(path,6 if recent else max_level,limit+1,offset)):
            d = summary(r) | {"char_count":r["chars"]}
            if recent:
                d.update(page(r["body"],0,1200))
            result.append(d)
        return {"path":path,"file_sha256":sha,"sections":result[:limit],
                "next_offset":offset+limit if len(result)>limit else None}

    def section(self, path, selector, offset=0, max_chars=12000, children=False, sha=None):
        sha = self.document(path,sha)
        rows = list(self.db.execute("SELECT * FROM docs WHERE path=? ORDER BY n",(path,)))
        if str(selector).isdigit():
            candidates = [r for r in rows if r["n"]==int(selector)]
        else:
            candidates = [r for r in rows if selector in (r["heading"],r["trail"])]
            if not candidates:
                candidates = [r for r in rows if selector.casefold() in r["heading"].casefold()]
        if len(candidates)!=1:
            raise ValueError("section missing or ambiguous, candidate indexes "+str([r["n"] for r in candidates[:20]]))
        r = candidates[0]
        d = summary(r)
        text = [r["body"]]
        if children:
            for child in rows[r["n"]+1:]:
                if child["level"] <= r["level"]:
                    break
                d["end_line"]=child["end"]
                text.append(child["body"])
        return d | {"file_sha256":sha} | page("".join(text),offset,max_chars)


def bounded(rows, limit):
    items = [dict(x) for x in rows]
    return {"matches":items[:limit],"truncated":len(items)>limit}


def summary(r):
    return dict(path=r["path"],section_index=r["n"],heading=r["heading"][:240],
                heading_path=r["trail"][:480],level=r["level"],start_line=r["start"],end_line=r["end"])


def window(s,needle):
    start = max(0,s.find(needle)-350) if len(s)>1600 else 0
    return ("…" if start else "") + s[start:start+1600]
