import atexit
import os
import sqlite3
import sys
import tempfile
import warnings
from pathlib import Path
from secrets import token_urlsafe
from typing import Optional

from flask import Flask


def _legacy_data_dirs(app_root: Path) -> tuple[Path, ...]:
    if app_root.parent.name == "_internal":
        return app_root.parent / "data", app_root.parent.parent / "data"
    return (app_root.parent / "data",)


def _backup_database(source: Path, destination: Path) -> None:
    source_connection = sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)
    destination_connection = sqlite3.connect(destination)
    try:
        source_connection.backup(destination_connection)
    finally:
        destination_connection.close()
        source_connection.close()


def _validate_database(path: Path) -> None:
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        result = connection.execute("PRAGMA quick_check").fetchone()
        if result is None or result[0] != "ok":
            raise sqlite3.DatabaseError("database integrity check failed")
    finally:
        connection.close()


def _migrate_legacy_data(legacy_dirs: tuple[Path, ...], data_dir: Path) -> Path:
    target_db = data_dir / "workbench.db"
    if target_db.exists():
        return data_dir
    legacy_dir = next(
        (candidate for candidate in legacy_dirs if (candidate / "workbench.db").is_file()),
        None,
    )
    if legacy_dir is None:
        return data_dir
    legacy_db = legacy_dir / "workbench.db"

    temporary_db = None
    target_installed = False
    try:
        data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=data_dir, prefix="workbench.db.", suffix=".migration", delete=False
        ) as handle:
            temporary_db = Path(handle.name)
        _backup_database(legacy_db, temporary_db)
        os.link(temporary_db, target_db)
        target_installed = True
        temporary_db.unlink()
    except FileExistsError:
        if target_installed:
            try:
                temporary_db.unlink(missing_ok=True)
            except OSError:
                warnings.warn(
                    "legacy data migration installed database but temporary cleanup did not complete",
                    UserWarning,
                    stacklevel=2,
                )
            return data_dir
        if temporary_db is not None:
            temporary_db.unlink(missing_ok=True)
        try:
            _validate_database(target_db)
        except (OSError, sqlite3.Error) as error:
            warnings.warn(
                f"legacy data migration failed; continuing with legacy data: {error}",
                UserWarning,
                stacklevel=2,
            )
            return legacy_dir
        return data_dir
    except (OSError, sqlite3.Error) as error:
        if target_installed:
            try:
                temporary_db.unlink(missing_ok=True)
            except OSError:
                warnings.warn(
                    "legacy data migration installed database but temporary cleanup did not complete",
                    UserWarning,
                    stacklevel=2,
                )
            return data_dir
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
        return _migrate_legacy_data(_legacy_data_dirs(app_root), data_dir)
    return app_root.parent / "data"


def default_browser_profile_dir(app_root: Path, data_dir: Path) -> Path:
    current_profile = data_dir / "browser-profile"
    if not getattr(sys, "frozen", False) or current_profile.exists():
        return current_profile
    for legacy_dir in _legacy_data_dirs(app_root):
        legacy_profile = legacy_dir / "browser-profile"
        if legacy_profile.is_dir() and any(legacy_profile.iterdir()):
            return legacy_profile
    return current_profile


def create_app(config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    app_root = Path(app.root_path)
    data_dir = default_data_dir(app_root)
    app.config.from_mapping(
        CSRF_TOKEN=token_urlsafe(32),
        DATABASE=str(data_dir / "workbench.db"),
        DATA_DIR=str(data_dir),
    )
    if config:
        app.config.update(config)
    data_dir = Path(app.config["DATA_DIR"])
    app.config.setdefault(
        "BROWSER_PROFILE_DIR", str(default_browser_profile_dir(app_root, data_dir))
    )

    from .db import close_db

    app.teardown_appcontext(close_db)
    from .web import bp

    app.register_blueprint(bp)
    from .sales_web import bp as sales_bp
    app.register_blueprint(sales_bp)

    @app.context_processor
    def inject_csrf_token():
        return {"csrf_token": app.config["CSRF_TOKEN"]}

    if "QUERY_SERVICE" in app.config:
        app.extensions["query_service"] = app.config["QUERY_SERVICE"]
    elif not app.config.get("TESTING"):
        from .provider import EnterpriseProvider
        from .query_service import QueryService

        provider = EnterpriseProvider(
            Path(app.config["BROWSER_PROFILE_DIR"]),
            data_dir / "diagnostics",
        )
        service = QueryService(app, provider)
        app.extensions["query_service"] = service
        atexit.register(service.shutdown)
    if "AI_ANALYSIS_SERVICE" in app.config:
        app.extensions["ai_analysis_service"] = app.config["AI_ANALYSIS_SERVICE"]
    elif not app.config.get("TESTING"):
        from .ai_service import AIAnalysisService

        ai_service = AIAnalysisService(app)
        app.extensions["ai_analysis_service"] = ai_service
        atexit.register(ai_service.shutdown)
    return app
