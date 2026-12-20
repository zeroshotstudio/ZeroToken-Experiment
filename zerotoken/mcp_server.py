"""Optional stdio transport. Fixed root, no command execution or installer tools."""
from .index import Index
from . import archive


def server(root, path=None, readonly=False):
    from mcp.server.fastmcp import FastMCP
    app = FastMCP("ZeroToken")

    def call(op,*args):
        index=Index(root,path,readonly)
        try:
            if op!="sync":
                index.ready()
            if op=="archive_search":
                return archive.search(index,*args)
            if op=="archive_read":
                return archive.read(index,*args)
            if op=="archive_put":
                return archive.put(index,*args)
            return getattr(index,op)(*args)
        finally:
            index.db.close()

    @app.tool()
    def brief() -> dict:
        """Get compact counts and top directories for this checkout."""
        return call("brief")

    @app.tool()
    def tree(prefix:str="",depth:int=2,limit:int=100) -> dict:
        """Inspect a bounded directory tree without listing the entire repository."""
        return call("tree",prefix,depth,min(100,max(1,limit)))

    @app.tool()
    def files(query:str="",glob:str="*",ext:str="",limit:int=25) -> dict:
        """Find source paths by exact filename or token."""
        return call("files",query,glob,ext,min(100,max(1,limit)))

    @app.tool()
    def search(query:str,glob:str="*",limit:int=8,literal:bool=False,around:int=1) -> dict:
        """Find ranked passages. For exact IDs use literal and read the returned lines."""
        return call("search",query,glob,min(100,max(1,limit)),literal,around)

    @app.tool()
    def toc(path:str,max_level:int=3,offset:int=0) -> dict:
        """List document sections, line ranges and hashes."""
        return call("toc",path,max_level,100,offset)

    @app.tool()
    def recent(path:str,limit:int=5) -> dict:
        """Read the latest headings in configured document order."""
        return call("toc",path,6,min(20,max(1,limit)),0,True)

    @app.tool()
    def section(path:str,selector:str,offset:int=0,max_chars:int=12000,
                include_children:bool=False,sha256:str="") -> dict:
        """Read a named or numbered section and page with next_offset."""
        return call("section",path,selector,offset,max_chars,include_children,sha256)

    @app.tool()
    def sync(full:bool=False,verify:bool=False) -> dict:
        """Refresh after changes. Use verify when timestamps may be misleading."""
        return call("sync",full,verify)

    @app.tool()
    def archive_search(query:str,limit:int=5) -> dict:
        """Search previously captured local command output."""
        return call("archive_search",query,min(50,max(1,limit)))

    @app.tool()
    def archive_read(ident:int,offset:int=0,limit:int=4000) -> dict:
        """Page through a local log by ID."""
        return call("archive_read",ident,offset,limit)

    @app.tool()
    def archive_put(ref:str,content:str) -> dict:
        """Archive short, non-sensitive text. Prefer CLI run for verbose commands."""
        import io
        return call("archive_put",ref,archive.capture(io.BytesIO(content.encode()),52428800))
    return app


def serve(root,path=None,readonly=False):
    server(root,path,readonly).run(transport="stdio")
