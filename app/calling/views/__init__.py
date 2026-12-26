from urllib.parse import urlparse

from flask import abort, request
from flask_login import current_user

from ...extensions import db
from ...models import User
from .. import CALL_ROLES, can_manage
from ..models import Customer

PER_PAGE = 20


def safe_next(default):
    target = request.form.get("next") or request.args.get("next")
    if target and not urlparse(target).netloc and target.startswith("/"):
        return target
    return default


def rm_users():
    return db.session.scalars(
        db.select(User).where(User.role.in_(CALL_ROLES), User.is_active.is_(True)).order_by(User.name)
    ).all()


def rm_choices(blank="— unassigned —"):
    return [(0, blank)] + [(u.id, u.name) for u in rm_users()]


def is_owner(customer) -> bool:
    return customer.owner_id == current_user.id


def can_work(customer) -> bool:
    """Call, edit, schedule: the owner, or a manager."""
    return is_owner(customer) or can_manage()


def get_customer(customer_id, work=False) -> Customer:
    c = db.session.get(Customer, customer_id) or abort(404)
    if can_manage() or is_owner(c):
        return c
    if c.owner_id is None and not work:
        return c  # unclaimed: anyone may look before claiming
    abort(403)


def visible_user_ids():
    """None = everyone (managers); otherwise only the current user's own data."""
    return None if can_manage() else [current_user.id]
