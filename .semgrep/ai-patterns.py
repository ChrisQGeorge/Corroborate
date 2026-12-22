import logging
import os
import traceback
import uvicorn
import jwt
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware

from .auth import current_user

logger = logging.getLogger(__name__)

# ruleid: air-09-debug-flags
app = FastAPI(debug=True)
# ruleid: air-09-debug-flags
app = FastAPI(docs_url="/docs")
# ok: air-09-debug-flags
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

# ruleid: air-04-cors-wildcard
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True)
# ok: air-04-cors-wildcard
app.add_middleware(object, allowed_hosts=["example.org"])

# ruleid: air-09-debug-flags
uvicorn.run("x:app", reload=True)
# ok: air-09-debug-flags
uvicorn.run("x:app")


# ruleid: air-06-route-without-auth
@app.get("/api/open")
def open_route():
    return {}


# ruleid: air-06-route-without-auth
@app.post("/api/open2")
async def open_route2(body: dict):
    return {}


# ok: air-06-route-without-auth
@app.get("/api/me")
def me(user=Depends(current_user)):
    return {}


# ok: air-06-route-without-auth
@app.get("/api/me2", dependencies=[Depends(current_user)])
def me2():
    return {}


# ok: air-06-route-without-auth
@app.get("/api/admin")
def admin(user=Depends(require_admin)):
    return {}


def forwarded(request: Request):
    # ruleid: air-12-forwarded-header-read
    ip = request.headers.get("X-Forwarded-For")
    # ruleid: air-12-forwarded-header-read
    host = request.headers["x-forwarded-host"]
    # ok: air-12-forwarded-header-read
    user = request.headers.get("x-auth-request-user")
    return ip, host, user


def tokens(t, key):
    # ruleid: air-13-jwt-verification-off
    jwt.decode(t, key, options={"verify_signature": False})
    # ruleid: air-13-jwt-verification-off
    jwt.decode(t, key, algorithms=["none"])
    # ruleid: air-13-jwt-verification-off
    jwt.decode(t, key)
    # ok: air-13-jwt-verification-off
    jwt.decode(t, key, algorithms=["RS256"])


def logs(request, settings, user):
    # ruleid: air-14-log-sensitive
    logger.info("req", request.headers)
    # ruleid: air-14-log-sensitive
    logger.debug("cfg %s", settings)
    # ruleid: air-14-log-sensitive
    logger.warning("t %s", user.access_token)
    # ok: air-14-log-sensitive
    logger.info("login ok for %s", user.name)
    # ruleid: air-14-log-print-sensitive
    print(request.headers)
    # ok: air-14-log-print-sensitive
    print("started")


# ruleid: air-02-secret-default
SECRET = os.getenv("COOKIE_SECRET", "changeme")
# ruleid: air-02-secret-default
KEY = os.environ.get("API_KEY", "dev")
# ok: air-02-secret-default
SECRET2 = os.getenv("COOKIE_SECRET")
# ok: air-02-secret-default
LEVEL = os.getenv("LOG_LEVEL", "info")


# ruleid: air-18-mutating-route-prefix
@app.post("/upload")
def upload(user=Depends(current_user)):
    return {}


# ok: air-18-mutating-route-prefix
@app.post("/api/things")
def things(user=Depends(current_user)):
    return {}


# ok: air-18-mutating-route-prefix
@app.get("/healthz", dependencies=[Depends(current_user)])
def hz():
    return {}


def errors(e):
    # ruleid: air-21-exception-in-response
    raise HTTPException(status_code=500, detail=str(e))
    # ruleid: air-21-exception-in-response
    raise HTTPException(status_code=500, detail=f"failed: {e}")
    # ruleid: air-21-exception-in-response
    return JSONResponse(content=traceback.format_exc())
    # ok: air-21-exception-in-response
    raise HTTPException(status_code=500, detail="internal error")


# ok: air-06-route-without-auth
@app.get("/healthz")
def healthz():
    return {"ok": True}
