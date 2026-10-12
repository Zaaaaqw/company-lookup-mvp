import atexit
from pathlib import Path
from typing import Optional

from flask import Flask


def create_app(config: Optional[dict] = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=str(Path(app.root_path).parent / "data" / "workbench.db"),
        DATA_DIR=str(Path(app.root_path).parent / "data"),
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
