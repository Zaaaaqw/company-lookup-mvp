import atexit
import os
import sys
from pathlib import Path
from typing import Optional

from flask import Flask


def default_data_dir(app_root: Path) -> Path:
    if getattr(sys, "frozen", False):
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / "CompanyLookupMVP"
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
