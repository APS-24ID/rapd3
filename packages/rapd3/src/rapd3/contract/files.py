"""A result's files, referenced by role (rapd3-result-summary.md section 5).

Consumers ask for a file by role, never by name: DIMPLE's input is "job <mxi>,
role `merged`".
"""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from rapd3.contract.base import Model, Sha256


class OnHub(Model):
    kind: Literal["hub"] = "hub"
    url: str = Field(min_length=1)


class OnStorage(Model):
    """A storage location the site names, and a path within it."""

    kind: Literal["storage"] = "storage"
    storage: str = Field(min_length=1)
    path: str = Field(min_length=1)


Where = Annotated[OnHub | OnStorage, Field(discriminator="kind")]


class FileRef(Model):
    role: str = Field(min_length=1)
    label: str | None = Field(None, description="what an `other` file is")
    name: str = Field(min_length=1)
    sha256: Sha256
    size: int = Field(ge=0)
    format: str = Field(min_length=1)
    where: Where

    @model_validator(mode="after")
    def _label(self):
        if self.role == "other" and not self.label:
            raise ValueError("an `other` file carries a label")
        return self
