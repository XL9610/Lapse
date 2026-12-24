"""Does a LightCraft version or lens database change make step 4 stale? (spec 12 LC-R16 item 2)

`lightcraft_staleness` reads only the project files and the version and lens count it is given; it
calls no program and writes nothing. `run_headless` uses it at its start and the UI uses the same
function when it loads a project. Step 4 is the one that reads the grading back and builds the
frames (step 5 to 7 follow it in WF-R3).
"""

from dataclasses import dataclass
from pathlib import Path

from lapse.core.workflow import Status
from lapse.project import open_project


@dataclass(frozen=True)
class LightCraftStaleness:
    """`recorded_version` None: the project has no version record (made by 0.21.1, "旧版本")."""

    version_changed: bool = False
    lens_database_changed: bool = False
    recorded_version: str | None = None
    version: str | None = None
    recorded_lenses: int | None = None
    lenses: int | None = None

    @property
    def stale(self) -> bool:
        return self.version_changed or self.lens_database_changed


def lightcraft_staleness(
    project_dir: Path | str, version: str | None, lenses: int | None
) -> LightCraftStaleness:
    """Whether step 4 of the project is stale because ``version`` or ``lenses`` differ from the
    ones recorded at its read-back.

    ``version`` is the `--version` number now ("unknown" when it could not be read) and ``lenses``
    the lens count of `lens.databaseStatus`; None means not known now (LightCraft not configured,
    or its lens database is being downloaded) and that part is not compared. A project without a
    record counts as another version; a record without a lens count is not compared. Nothing is
    stale while step 4 is not done, and a project that does not exist is not stale.
    """
    try:
        project = open_project(Path(project_dir)).project
    except FileNotFoundError:
        return LightCraftStaleness()
    if project.workflow.status(4) is not Status.DONE or version is None:
        return LightCraftStaleness()
    record = project.lightcraft
    recorded_version = None if record is None else record.version
    recorded_lenses = None if record is None else record.lenses
    return LightCraftStaleness(
        version_changed=recorded_version != version,
        lens_database_changed=(
            lenses is not None and recorded_lenses is not None and recorded_lenses != lenses
        ),
        recorded_version=recorded_version,
        version=version,
        recorded_lenses=recorded_lenses,
        lenses=lenses,
    )
