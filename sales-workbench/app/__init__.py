import atexit
import os
import shutil
import sys
import tempfile
import warnings
from pathlib import Path
from typing import Optional

from flask import Flask


def _migrate_legacy_data(legacy_dir: Path, data_dir: Path) -> Path:
    legacy_db = legacy_dir / "workbench.db"
    target_db = data_dir / "workbench.db"
    if not legacy_db.is_file() or target_db.exists():
        return data_dir

    temporary_db = None
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=data_dir, prefix="workbench.db.", suffix=".migration", delete=False
        ) as handle:
            temporary_db = Path(handle.name)
        shutil.copy2(legacy_db, temporary_db)
        os.link(temporary_db, target_db)
        temporary_db.unlink()
    except OSError as error:
        if temporary_db is not None:
            temporary_db.unlink(missing_ok=True)
        warnings.warn(
            f"legacy data migration failed; continuing with legacy data: {error}",
            UserWarning,
            stacklevel=2,
        )
        return legacy_dir
    return data_dir


def default_data_dir(app_root: Path) -> Path:
    if getattr(sys, "frozen", False):
        data_dir = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CompanyLookupMVP"
        install_root = app_root.parent.parent if app_root.parent.name == "_internal" else app_root.parent
        return _migrate_legacy_data(install_root / "data", data_dir)
    return app_root.parent / "data"


def create_app(config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    data_dir = default_data_dir(Path(app.root_path))
    app.config.from_mapping(
        DATABASE=str(data_dir / "workbench.db"),
        DATA_DIR=str(data_dir),
    )
    if config:
        app.config.update(config)

    from .db import close_db

    app.teardown_appcontext(close_db)
    from .web import bp

    app.register_blueprint(bp)
    if "QUERY_SERVICE" in app.config:
        app.extensions["query_service"] = app.config["QUERY_SERVICE"]
    elif not app.config.get("TESTING"):
        from .provider import EnterpriseProvider
        from .query_service import QueryService

        data_dir = Path(app.config["DATA_DIR"])
        provider = EnterpriseProvider(
            data_dir / "browser-profile",
            data_dir / "diagnostics",
        )
        service = QueryService(app, provider)
        app.extensions["query_service"] = service
        atexit.register(service.shutdown)
    return app
