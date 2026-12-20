"""Explicit, local storage of non-sensitive output only."""
import re
import subprocess
from collections import deque
from .index import bounded, page, query


def redact(s):
    s = re.sub(r"(?i)(authorization|password|api[_-]?key|token|secret)\s*[:=]\s*[^\r\n]+", r"\1=[redacted]",s)
    return re.sub(r"(?i)\b(bearer\s+|gh[pousr]_|sk-)[\w.\-/+=]+","[redacted]",s)


def capture(stream, cap):
    chunks = deque()
    total = retained = 0
    while True:
        chunk = stream.read(16384)
        if not chunk:
            break
        total += len(chunk)
        retained += len(chunk)
        chunks.append(chunk)
        while retained-len(chunks[0])>=cap:
            retained -= len(chunks.popleft())
    raw = b"".join(chunks)[-cap:]
    if total>cap:
        raw = raw.partition(b"\n")[2] if b"\n" in raw else raw
    text = redact(raw.decode("utf8","replace"))
    safe = text.encode()
    return total, safe[-cap:].decode("utf8","ignore"), total>cap or len(safe)>cap


def put(index, ref, captured):
    if not ref.strip() or len(ref)>120:
        raise ValueError("use a short non-sensitive reference")
    total, body, clipped = captured
    cap = index.c["archive_max_bytes"]
    if len(body.encode())>cap:
        body = body.encode()[-cap:].decode("utf8","ignore")
        clipped = True
    db = index.db
    with db:
        ident = db.execute("INSERT INTO logs(ref,body,size) VALUES(?,?,?)",
                           (redact(ref),body,len(body.encode()))).lastrowid
        db.execute("""DELETE FROM logs WHERE id IN (SELECT id FROM
                   (SELECT id, row_number() OVER (ORDER BY id DESC) n,
                    sum(size) OVER (ORDER BY id DESC) bytes FROM logs)
                    WHERE n>? OR bytes>?)""",
                   (index.c["archive_max_entries"],index.c["archive_max_bytes"]))
    return dict(id=ident,input_bytes=total,truncated=clipped)


def search(index, q, limit=5):
    rows = index.db.execute("""SELECT logs.id,logs.ref,logs.created,
            substr(snippet(logs_fts,1,'','','…',20),1,400) AS snippet
            FROM logs_fts JOIN logs ON logs.id=logs_fts.rowid WHERE logs_fts MATCH ?
            ORDER BY rank,logs.id DESC LIMIT ?""",(query(q),limit+1))
    return bounded(rows,limit)


def read(index, ident, offset=0, limit=4000):
    row = index.db.execute("SELECT * FROM logs WHERE id=?",(ident,)).fetchone()
    if not row:
        raise ValueError("missing or expired archive entry")
    return dict(id=ident,ref=row["ref"]) | page(row["body"],offset,limit)


def run(index, ref, argv):
    if not argv:
        raise ValueError("supply a command after --")
    with subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as proc:
        captured = capture(proc.stdout,index.c["archive_max_bytes"])
        code = proc.wait()
    result = dict(exit_code=code,tail=captured[1][-640:])
    try:
        result.update(put(index,ref,captured))
    except Exception as exc:
        result.update(archive_error=type(exc).__name__)
    return result, code if code>=0 else 128-code
