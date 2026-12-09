"""Reuse Nordic B03 authenticated Drive transport; verify only approved immutable inputs."""
import hashlib,json,os
from pathlib import Path
import requests
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import AuthorizedSession

ROOT=Path(__file__).resolve().parent
lock=json.loads((ROOT/"AUDIO_ASSEMBLY_LOCK.json").read_text())
out=Path(os.environ["RUNNER_TEMP"])/"sound-source"
out.mkdir(exist_ok=False)
scopes=["https://www.googleapis.com/auth/drive.readonly"]
sa=os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON","").strip()
refresh=os.environ.get("GDRIVE_OAUTH_REFRESH_TOKEN","").strip()
if sa:
    creds=service_account.Credentials.from_service_account_info(json.loads(sa),scopes=scopes)
elif refresh and os.environ.get("GDRIVE_OAUTH_CLIENT_ID") and os.environ.get("GDRIVE_OAUTH_CLIENT_SECRET"):
    creds=Credentials(token=None,refresh_token=refresh,token_uri="https://oauth2.googleapis.com/token",client_id=os.environ["GDRIVE_OAUTH_CLIENT_ID"],client_secret=os.environ["GDRIVE_OAUTH_CLIENT_SECRET"],scopes=scopes)
else:
    raise SystemExit("Existing Nordic Drive transport credentials unavailable in this runner; no private media exposed.")
creds.refresh(Request())
session=AuthorizedSession(creds)
for file_id,name,digest,size in [
    ("1HDI2V5P9q-hXgVi9nZYq6KppxZSFqlos","Score.wav",lock["score_sha256"],36417040),
    ("11EKQCh0laYUab_b4voU0gmuSrLYXrWgM","Archive.zip",lock["archive_sha256"],96032181),
]:
    target=out/name
    h=hashlib.sha256();count=0
    with session.get("https://www.googleapis.com/drive/v3/files/"+file_id,params={"alt":"media"},stream=True,timeout=120) as response:
        response.raise_for_status()
        with target.open("wb") as dest:
            for chunk in response.iter_content(1024*1024):
                if chunk:
                    count+=len(chunk);assert count<=size
                    dest.write(chunk);h.update(chunk)
    assert count==size and h.hexdigest()==digest,name
    print(name+" — original Drive bytes verified")
