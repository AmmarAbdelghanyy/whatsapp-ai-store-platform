"""Platform operator commands (SRS 3.3). Run from backend/:

    uv run python -m app.ops subscription show --owner-email owner@example.com
    uv run python -m app.ops subscription extend --owner-email owner@example.com --plan monthly
    uv run python -m app.ops subscription extend --store-id <uuid> --plan yearly --count 2
    uv run python -m app.ops subscription extend --owner-email owner@example.com \\
        --plan trial --days 14 --note "Demo store"

They connect with DATABASE_URL, like the API server. Every change is written to the
store's audit log with actor "operator". Commands for WhatsApp numbers and claim codes
come with the WhatsApp milestone (docs/architecture/07-whatsapp.md).
"""

import argparse
import asyncio
import sys
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import TextIO

from app.core.config import get_settings
from app.core.db import Database
from app.core.errors import AppError
from app.core.tenancy import store_context
from app.modules.identity import service as identity
from app.modules.stores import service as stores
from app.modules.stores.models import Store, SubscriptionPlan
from app.modules.stores.subscriptions import SubscriptionStatus


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return number


def _add_store_arguments(parser: argparse.ArgumentParser) -> None:
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--owner-email", help="The store owner's login email.")
    which.add_argument("--store-id", type=uuid.UUID, help="The store's id.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.ops", description="Platform operator commands (SRS 3.3)."
    )
    groups = parser.add_subparsers(dest="group", required=True)

    subscription = groups.add_parser(
        "subscription", help="Show, activate or extend a store's subscription (SRS 4.12)."
    )
    actions = subscription.add_subparsers(dest="action", required=True)

    show = actions.add_parser("show", help="Show a store's subscription status.")
    _add_store_arguments(show)

    extend = actions.add_parser(
        "extend",
        help="Activate or extend a subscription.",
        description="While the store is active, the new period joins on to the current one. "
        "Otherwise it starts now.",
    )
    _add_store_arguments(extend)
    extend.add_argument("--plan", required=True, choices=[plan.value for plan in SubscriptionPlan])
    extend.add_argument(
        "--count", type=_positive_int, default=1, help="Months or years to add (default 1)."
    )
    extend.add_argument(
        "--days", type=_positive_int, help="Length of a trial in days (only with --plan trial)."
    )
    extend.add_argument("--note", help="Why, e.g. 'Paid by bank transfer, reference 1234'.")
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.group == "subscription" and args.action == "extend":
        if args.plan == SubscriptionPlan.TRIAL and (args.days is None or args.count != 1):
            parser.error("--plan trial needs --days, and no --count")
        if args.plan != SubscriptionPlan.TRIAL and args.days is not None:
            parser.error("--days is only for --plan trial; use --count for months or years")
    return args


def _when(moment: datetime | None) -> str:
    return moment.strftime("%Y-%m-%d %H:%M UTC") if moment else "-"


def _print_status(out: TextIO, store: Store, status: SubscriptionStatus) -> None:
    agent = "the AI agent may answer" if status.agent_allowed else "the AI agent is off"
    print(f"Store:        {store.name} ({store.id})", file=out)
    print(f"State:        {status.state.value} ({agent})", file=out)
    print(f"Plan:         {status.plan or '-'}", file=out)
    print(f"Covered to:   {_when(status.ends_at)}", file=out)
    print(f"Grace until:  {_when(status.grace_ends_at)}", file=out)


async def _store_id(db: Database, args: argparse.Namespace) -> uuid.UUID | None:
    if args.store_id is not None:
        return args.store_id
    owner_id = await identity.find_user_id_by_email(db, args.owner_email)
    if owner_id is None:
        return None
    return await stores.find_store_id_for_owner(db, owner_id)


async def run(args: argparse.Namespace, db: Database, out: TextIO, err: TextIO) -> int:
    """Runs one parsed command. Returns the process exit code."""
    store_id = await _store_id(db, args)
    if store_id is None:
        print("No store found for that owner email.", file=err)
        return 1
    try:
        # Services act on the store in the current context, as they do for API requests.
        with store_context(store_id):
            if args.action == "extend":
                change = await stores.extend_subscription(
                    db,
                    plan=SubscriptionPlan(args.plan),
                    count=args.count,
                    days=args.days,
                    note=args.note,
                )
                print(
                    f"{change.action}: {change.plan.value} from {_when(change.starts_at)} "
                    f"to {_when(change.ends_at)}",
                    file=out,
                )
            store, status = await stores.get_current_store(db)
    except AppError as exc:
        print(exc.message, file=err)
        return 1
    _print_status(out, store, status)
    return 0


async def _main(args: argparse.Namespace) -> int:
    db = Database(get_settings().database_url)
    try:
        return await run(args, db, sys.stdout, sys.stderr)
    finally:
        await db.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(_main(parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
