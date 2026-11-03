"""`argus-admin`: local administration commands.

    argus-admin principals add --kind operator
    argus-admin principals add --kind agent
    argus-admin principals add --kind executor --uav uav-1
    argus-admin principals list
    argus-admin principals revoke <principal-id>

The credential file is ``ARGUS_PRINCIPALS_FILE`` (default ``data/principals.json``). A new
token is printed exactly once; only its SHA-256 is stored.
"""

import argparse
import sys
from uuid import UUID

from argus_contracts import PrincipalKind

from argus_backend.infrastructure.auth import PrincipalStore
from argus_backend.infrastructure.settings import Settings


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="argus-admin", description=__doc__.split("\n")[0])
    groups = parser.add_subparsers(dest="group", required=True)
    principals = groups.add_parser("principals", help="manage operator/agent/executor keys")
    commands = principals.add_subparsers(dest="command", required=True)

    add = commands.add_parser("add", help="create a principal and print its token once")
    add.add_argument("--kind", required=True, choices=[kind.value for kind in PrincipalKind])
    add.add_argument("--uav", help="UAV identity (required for executors), e.g. uav-1")

    commands.add_parser("list", help="list principals (no secrets)")

    revoke = commands.add_parser("revoke", help="revoke a principal's token")
    revoke.add_argument("principal_id", type=UUID)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    store = PrincipalStore(Settings.from_environment().principals_file)
    try:
        return _run(args, store)
    except KeyError as error:
        print(f"error: {error.args[0]}", file=sys.stderr)
        return 1
    except (ValueError, OSError) as error:  # invalid input, malformed or unsafe store
        print(f"error: {error}", file=sys.stderr)
        return 2


def _run(args: argparse.Namespace, store: PrincipalStore) -> int:
    if args.command == "add":
        principal, token = store.add(PrincipalKind(args.kind), uav_id=args.uav)
        print(f"principal_id: {principal.principal_id}")
        print(f"kind:         {principal.kind.value}")
        if principal.uav_id:
            print(f"uav_id:       {principal.uav_id}")
        print(f"scopes:       {', '.join(scope.value for scope in principal.scopes)}")
        print(f"token:        {token}")
        print(
            "Store this token now; it is not saved and cannot be shown again. "
            "Do not commit it or paste it into model context.",
            file=sys.stderr,
        )
        return 0

    if args.command == "list":
        for record in store.load():
            p = record.principal
            status = f"revoked {record.revoked_at.isoformat()}" if record.revoked_at else "active"
            print(
                f"{p.principal_id}  {p.kind.value:<8}  {p.uav_id or '-':<7}  {status:<10}  "
                f"{','.join(scope.value for scope in p.scopes)}"
            )
        return 0

    if args.command == "revoke":
        record = store.revoke(args.principal_id)
        print(f"revoked {record.principal.principal_id} at {record.revoked_at.isoformat()}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
