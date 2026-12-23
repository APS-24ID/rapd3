"""The HTTP interface to entering projects and samples together, by sheet or by grid.

`read` turns a sheet into a draft and `check` a draft into a plan; neither writes.
`save` writes the plan that was checked. The website's grid and an agent start from
the draft `now` gives, or from none, and use `check` and `save`.
"""

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import Base64Bytes, BaseModel, ConfigDict, Field

from rapd3.hub import sheet
from rapd3.hub.entry import Now, Plan, Saved
from rapd3.hub.sheet import Draft


class SheetFile(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    content: Base64Bytes = Field(max_length=sheet.LARGEST, description="the sheet, in base64")


class Save(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: Draft
    fingerprint: str = Field(description="of the plan `check` gave")
    leave_out: bool = Field(False, description="save the good rows although others have errors")
    file: SheetFile | None = Field(None, description="the sheet it was read from, to be kept")


class UploadOut(BaseModel):
    upload_id: str
    at: str
    by: dict
    name: str
    sha256: str
    counts: dict[str, int]


def add_entry(api: APIRouter, hub, found, who) -> None:
    """The addresses. `found` calls the hub, giving its refusals as HTTP errors;
    `who(request)` is who asks."""
    base = "/groups/{group_id}/sample-sheet"

    @api.post(
        f"{base}/read",
        response_model=Draft,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {sheet.TYPE: {"schema": {"type": "string", "format": "binary"}}},
            }
        },
    )
    async def read_sheet(group_id: str, request: Request) -> Draft:
        """The draft in an .xlsx sheet, sent as the body. Writes nothing."""
        content = bytearray()
        async for chunk in request.stream():
            content += chunk
            if len(content) > sheet.LARGEST:
                raise HTTPException(413, f"larger than {sheet.LARGEST // 1_000_000} MB")
        await run_in_threadpool(found, hub.records.get, "group", group_id)
        return await run_in_threadpool(found, sheet.read, bytes(content))

    @api.get(f"{base}/now", response_model=Now)
    def draft_of_now(
        group_id: str,
        puck: list[str] | None = Query(None),  # noqa: B008
    ) -> Now:
        """The group's projects and current pucks, or those of the pucks named that it
        has, as a draft to change and save."""
        return found(hub.entry.now, group_id, pucks=puck)

    @api.post(f"{base}/check", response_model=Plan)
    def check_draft(group_id: str, draft: Draft) -> Plan:
        """What saving a draft would change, and what is wrong with it. Writes nothing."""
        return found(hub.entry.check, group_id, draft)

    @api.post(f"{base}/save", response_model=Saved)
    def save_draft(group_id: str, save: Save, request: Request) -> Saved:
        """Save what was checked, all together. 409 if the plan would now be another;
        422 if it has errors, unless told to leave those rows out."""
        return found(
            hub.entry.save,
            group_id,
            save.draft,
            save.fingerprint,
            by=who(request),
            leave_out=save.leave_out,
            file=(save.file.name, save.file.content) if save.file else None,
        )

    @api.get(f"{base}/download", response_class=Response)
    def download_sheet(
        group_id: str,
        blank: bool = False,
        puck: list[str] | None = Query(None),  # noqa: B008
    ) -> Response:
        """A sheet of the group's projects and current pucks, or of the pucks named;
        or a blank one."""
        found(hub.records.get, "group", group_id)
        content = sheet.write() if blank else found(hub.entry.download, group_id, pucks=puck)
        return _sheet(content, f"samples-{sheet.VERSION}.xlsx")

    @api.get(f"{base}/uploads", response_model=list[UploadOut])
    def list_uploads(group_id: str) -> list[dict]:
        """The sheets saved for the group, newest first."""
        return [
            {
                "upload_id": u.id,
                "at": u.at,
                "by": u.by,
                "name": u.name,
                "sha256": u.sha256,
                "counts": u.counts,
            }
            for u in found(hub.entry.uploads, group_id)
        ]

    @api.get(f"{base}/uploads/{{upload_id}}", response_class=Response)
    def get_upload(group_id: str, upload_id: str) -> Response:
        """A sheet as it was uploaded."""
        return _sheet(found(hub.entry.upload, group_id, upload_id).content, f"{upload_id}.xlsx")


def _sheet(content: bytes, name: str) -> Response:
    return Response(
        content,
        media_type=sheet.TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
