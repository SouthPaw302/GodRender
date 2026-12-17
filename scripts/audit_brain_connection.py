"""Read-only Brain connection probe. No token, spreadsheet cells or user data logged."""
import json
from render import brain_sync
from studio import brain_reference
from urllib.parse import urlencode
def main():
    report={"schema":"godrender.brain-connection-audit.v1","configured":False,"live_read":False,"write_attempted":False}
    try:
        token=brain_sync._credentials(read_only=True)
        report["configured"]=bool(token)
        if token:
            url=brain_sync.BASE.rstrip("/") + ":batchGet?" + urlencode({"ranges":brain_reference.RANGES},doseq=True)
            data=brain_sync._call("GET",url,token).get("valueRanges",[])
            report["live_read"]=len(data)==len(brain_reference.RANGES)
            report["range_counts"]=[len(x.get("values",[])) for x in data]
        report["status"]="LIVE_READ_VERIFIED" if report["live_read"] else "NOT_CONFIGURED_OR_INCOMPLETE"
    except Exception as ex:
        report["status"]="READ_FAILED"
        report["error_type"]=type(ex).__name__
    print("BRAIN_CONNECTION",json.dumps(report))
if __name__=="__main__":main()
