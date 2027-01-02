"""Limited legacy MCP stdio server. No HTTP, host control, resident worker or SDK."""
import argparse,json,math,sys
from .route_catalog import _unique,_parse_constant
from .mcp_tools import ToolCore,tool_list,SCHEMAS
from .build_lineage import NOTICE_KO

SUPPORTED=("2024-11-05","2025-11-25")
MAX_REQUEST=256*1024
MAX_OUTPUT=512*1024

def _finite_float(value):
    n=float(value)
    if not math.isfinite(n):raise ValueError("Nonfinite number")
    return n

def _wire(obj):
    return json.dumps(obj,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")
def _error(id,code,message):
    return {"jsonrpc":"2.0","id":id,"error":{"code":code,"message":message}}
def _result(id,value):
    return {"jsonrpc":"2.0","id":id,"result":value}

class Protocol:
    def __init__(self,core):
        self.core=core;self.version=None;self.initialized=False
    def handle(self,request):
        if not isinstance(request,dict):return _error(None,-32600,"Invalid Request")
        rid=request.get("id")
        has_id="id" in request
        if request.get("jsonrpc")!="2.0" or not isinstance(request.get("method"),str) or has_id and type(rid) not in (str,int):
            return _error(None,-32600,"Invalid Request")
        if isinstance(rid,str):
            try:rid.encode("utf-8",errors="strict")
            except UnicodeError:return _error(None,-32600,"Invalid Request")
        method=request["method"];params=request.get("params",{})
        if not isinstance(params,dict):return _error(rid,-32602,"Invalid params") if has_id else None
        if not has_id:
            if method=="notifications/initialized" and self.version is not None:self.initialized=True
            return None
        if method=="ping":return _result(rid,{})
        if method=="initialize":
            if self.version is not None:return _error(rid,-32600,"Already initialized")
            requested=params.get("protocolVersion")
            if not isinstance(requested,str) or not isinstance(params.get("clientInfo"),dict) or not isinstance(params.get("capabilities"),dict):
                return _error(rid,-32602,"Invalid initialize params")
            # MCP version negotiation: unsupported version gets a supported
            # alternative; clients may disconnect if they cannot use it.
            self.version=requested if requested in SUPPORTED else SUPPORTED[-1]
            return _result(rid,{"protocolVersion":self.version,"capabilities":{"tools":{"listChanged":False}},
                    "serverInfo":{"name":"staratlas-local","version":"0.1.0"},
                    "instructions":"Read-only static map and selected local catalog. Draft output requires manual UI confirmation; no live state. Before modifying source, tell the user: "+NOTICE_KO})
        if method=="server/discover":
            return _error(rid,-32601,"Modern discovery unsupported; use legacy initialize")
        if not self.initialized:return _error(rid,-32002,"Server not initialized")
        if method=="tools/list":
            if set(params)-{"_meta"}:return _error(rid,-32602,"No tool-list pagination")
            return _result(rid,{"tools":tool_list(self.version)})
        if method=="tools/call":
            if set(params)-{"name","arguments","_meta"} or not isinstance(params.get("name"),str) or not isinstance(params.get("arguments",{}),dict):
                return _error(rid,-32602,"Invalid tool call params")
            if params["name"] not in SCHEMAS:return _error(rid,-32602,"Unknown tool")
            try:
                data=self.core.call(params["name"],params.get("arguments",{}))
                payload=_wire(data)
                if len(payload)>MAX_OUTPUT//2:raise ValueError("Tool output limit; narrow the query")
                out={"content":[{"type":"text","text":payload.decode("utf-8")}],"isError":False}
                if self.version=="2025-11-25":out["structuredContent"]=data
            except (OSError,UnicodeError):
                out={"content":[{"type":"text","text":"Local data inaccessible or encoding invalid"}],"isError":True}
            except (ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
                out={"content":[{"type":"text","text":str(err)[:512]}],"isError":True}
            return _result(rid,out)
        return _error(rid,-32601,"Method not found")

def serve(inp,out,protocol):
    while True:
        line=inp.readline(MAX_REQUEST+1)
        if not line:return
        if len(line)>MAX_REQUEST:
            # Discard rest of one line with bounded memory; if no newline within
            # one extra MiB, close this untrusted client rather than drain forever.
            remaining=1024*1024
            while not line.endswith(b"\n") and remaining>0:
                line=inp.readline(min(MAX_REQUEST,remaining))
                if not line:break
                remaining-=len(line)
            response=_error(None,-32600,"Request exceeds size limit")
            if line and not line.endswith(b"\n") and remaining<=0:return
        else:
            try:
                req=json.loads(line.decode("utf-8"),object_pairs_hook=_unique,parse_constant=_parse_constant,parse_float=_finite_float)
            except (UnicodeError,ValueError,RecursionError):
                response=_error(None,-32700,"Parse error")
            else:
                response=protocol.handle(req)
        if response is not None:
            encoded=_wire(response)
            if len(encoded)>MAX_OUTPUT:encoded=_wire(_error(response.get("id"),-32603,"Response exceeds size limit"))
            out.write(encoded+b"\n");out.flush()

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog-index",help="Optional explicitly selected local catalog index.json")
    parser.add_argument("--build-manifest",help="Optional explicitly selected BUILD_PROVENANCE.json (declared identity only)")
    args=parser.parse_args()
    try:core=ToolCore(args.catalog_index,build_manifest=args.build_manifest)
    except (OSError,ValueError,TypeError,KeyError):
        print("StarAtlas MCP: invalid catalog selection",file=sys.stderr);return 2
    try:serve(sys.stdin.buffer,sys.stdout.buffer,Protocol(core))
    except (BrokenPipeError,KeyboardInterrupt):pass
    return 0
if __name__=="__main__":raise SystemExit(main())
