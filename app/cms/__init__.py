"""Website content management: every editable block of the public site.

The tables belong to the website (created by the API); this package only adds
`cms_change_log`, created by `flask cms-init`.
"""
import click


def register_cms(app):
    from . import models  # noqa: F401 — register the mappers
    from .views import cms_bp
    from . import branding  # noqa: F401 — adds /website/branding to cms_bp

    app.register_blueprint(cms_bp)

    @app.cli.command("cms-init")
    def cms_init():
        """Create the cms_change_log table (website tables are owned by the API)."""
        from ..extensions import db
        from .models import ChangeLog

        ChangeLog.__table__.create(db.engine, checkfirst=True)
        click.echo("✓ cms_change_log created / verified.")
