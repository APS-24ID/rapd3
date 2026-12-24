"""The HTTP interface to share links (`shares.py`, ADR 0023).

For whoever may see a result: making a link to it, listing its links, ending one. Only
where the hub knows who asks: with sign-in, or in the development view.

For whoever holds a link: `SHARED_PATHS`, which need no session and take none. The
link is `/shared/{share_id}#{token}`. A browser never sends what follows the `#`, so
the token is in no log on the way; the page sends it in the body of `open`, which
answers with a cookie for that link's addresses alone. Everything a link can reach is
served here.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from rapd3.hub.models import Share
from rapd3.hub.shares import DEFAULT_DAYS, Limit, NoShare

SHARED = "/shared/{share_id}"
SHARED_PATHS = (SHARED, f"{SHARED}/open", f"{SHARED}/files/{{name}}")
COOKIE_S = 12 * 3600
WRONG_A_MINUTE = 20  # from one address, before it is told to wait
USES_A_MINUTE = 120  # of one link
LARGEST_OPENING = 1000  # bytes
# On the shared page and all it reads
HEADERS = {
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
}


class Out(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class NewShare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["view", "download"]
    days: Literal[7, 30, 90, 365] = DEFAULT_DAYS


class ShareOut(Out):
    share_id: str
    mode: str = Field(description="view, or download: also the processed data")
    state: str = Field(
        description="working, expired, ended, or stopped: whoever made it may no longer "
        "see the result"
    )
    made: str
    made_by: str = Field(description="their name")
    expires: str
    ended: str | None
    opened: int = Field(description="how many times")
    downloaded: int = Field(description="files, how many times")
    last_used: str | None


class MadeShare(Out):
    share: ShareOut
    link: str = Field(description="shown only here: the hub keeps no copy")


class Opening(BaseModel):
    token: str = Field(max_length=200)


class SharedProgram(Out):
    name: str | None
    version: str | None


class SharedFile(Out):
    role: str
    name: str
    size: int
    sha256: str
    format: str


class SharedResult(Out):
    """All that a link shows of a result."""

    mode: str
    expires: str
    question: str
    outcome: str
    superseded: bool = Field(description="it was wrong, and another result corrects it")
    summary_version: str
    summary: dict[str, Any]
    blocks: list[dict[str, Any]]
    pipeline: str | None
    pipeline_version: str | None
    programs: list[SharedProgram]
    finished: str | None
    files: list[SharedFile] = Field(description="those the link gives; none to look only")


def add_shares(
    api: APIRouter,
    hub,
    found,
    *,
    who: Callable[[Request], dict],
    may_see: Callable[[str, str], bool] | None,
    where: Callable[[dict], Path | None],
    public_url: str | None = None,
) -> None:
    """The addresses. `may_see(user_id, result_id)`: whether someone may see a result
    now; None on a hub that does not know who asks, where nothing can be shared and no
    link works. `where` finds a file on this machine. `public_url`: where people reach
    the hub, for the links."""
    wrong, uses = Limit(WRONG_A_MINUTE), Limit(USES_A_MINUTE)

    def still(share: Share) -> bool:
        return may_see is not None and may_see(share.by["id"], share.result_id)

    def share_dict(share: Share) -> dict:
        if share.ended:
            state = "ended"
        elif not hub.shares.current(share):
            state = "expired"
        else:
            state = "working" if still(share) else "stopped"
        return {
            "share_id": share.id,
            "mode": share.mode,
            "state": state,
            "made": share.made,
            "made_by": share.by.get("name") or share.by["id"],
            "expires": share.expires,
            "ended": share.ended,
            "opened": share.opened,
            "downloaded": share.downloaded,
            "last_used": share.last_used,
        }

    def sharing() -> None:
        if may_see is None:
            raise HTTPException(403, "results can be shared only where people sign in")

    @api.get("/results/{result_id}/shares", response_model=list[ShareOut])
    def list_shares(result_id: str) -> list[dict]:
        """The links made to a result, newest first, without their tokens."""
        sharing()
        return [share_dict(s) for s in found(hub.shares.of, result_id)]

    @api.post("/results/{result_id}/shares", response_model=MadeShare, status_code=201)
    def make_share(result_id: str, new: NewShare, request: Request, response: Response) -> dict:
        """A link that opens this one result for whoever holds it."""
        sharing()
        by = who(request)
        found(hub.result, result_id)
        if not may_see(by["id"], result_id):  # such as this machine's key, which is no one
            raise HTTPException(403, "a link is made by a person who may see the result")
        share, token = found(hub.shares.make, result_id, new.mode, new.days, by=by)
        response.headers["Cache-Control"] = "no-store"
        base = (public_url or str(request.base_url)).rstrip("/")
        return {"share": share_dict(share), "link": f"{base}/shared/{share.id}#{token}"}

    @api.post("/results/{result_id}/shares/{share_id}/end", response_model=ShareOut)
    def end_share(result_id: str, share_id: str, request: Request) -> dict:
        """The link stops working at once."""
        sharing()
        return share_dict(found(hub.shares.end, result_id, share_id, by=who(request)))

    # For whoever holds a link

    def cookie(request: Request) -> tuple[str, bool]:
        secure = (public_url or str(request.base_url)).startswith("https://")
        return ("__Secure-rapd3-share" if secure else "rapd3-share"), secure

    def opened(request: Request, share_id: str, token: str | None) -> Share:
        """The share, if the token opens it. A right token is never made to wait for
        another caller's wrong ones."""
        try:
            return hub.shares.opened_by(share_id, token or "", still)
        except NoShare as error:
            if token and wrong.over(request.client.host if request.client else ""):
                raise HTTPException(429, "too many tries: wait a minute") from None
            raise HTTPException(404, str(error)) from None

    def used(share: Share, what: str, **more) -> None:
        if uses.over(share.id):
            raise HTTPException(429, "this link is used too often: wait a minute")
        found(hub.shares.used, share, what, **more)

    @api.post(f"{SHARED}/open", status_code=204)
    def open_share(share_id: str, opening: Opening, request: Request) -> Response:
        """The token, for a cookie good for this link's addresses alone."""
        opened(request, share_id, opening.token)
        name, secure = cookie(request)
        response = Response(status_code=204)
        response.set_cookie(
            name,
            opening.token,
            max_age=COOKIE_S,
            path=str(request.url.path).removesuffix("/open"),
            secure=secure,
            httponly=True,
            samesite="strict",
        )
        return response

    @api.get(SHARED, response_model=SharedResult)
    def read_shared(share_id: str, request: Request) -> dict:
        """The result, as its link shows it."""
        share = opened(request, share_id, request.cookies.get(cookie(request)[0]))
        shown = found(hub.shares.read, share)
        used(share, "opened")
        return shown

    @api.get(f"{SHARED}/files/{{name}}")
    def get_shared_file(share_id: str, name: str, request: Request) -> FileResponse:
        """One of the files the link gives."""
        share = opened(request, share_id, request.cookies.get(cookie(request)[0]))
        ref = found(hub.shares.file, share, name)
        path = where(ref["where"])
        if path is None or not path.is_file():
            raise HTTPException(404, "this file is not kept any more")
        used(share, "downloaded", file=name)
        return FileResponse(path, filename=name, media_type="application/octet-stream")
