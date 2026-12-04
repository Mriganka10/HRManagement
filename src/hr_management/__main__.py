"""Command line:

    python -m hr_management [serve] [--host 127.0.0.1] [--port 8000] [--reload]
    python -m hr_management create-hr --email hr@kairoz.com --name "HR Admin" [--role hr_admin|hr|admin]
    python -m hr_management create-admin --email admin@kairoz.com --name "Admin"   # payroll, compliance (KZA…)
    python -m hr_management seed-demo          # demo employees, attendance, payslips (not in production)
    python -m hr_management init-db            # create/upgrade tables and reference data, then exit
    python -m hr_management download-face-models   # face check-in models (~39 MB), once per server
    python -m hr_management code-runner [--port 8090]   # sandbox service that runs interview code
    python -m hr_management ats-benchmark      # check the resume scorer on the built-in calibration set
    python -m hr_management download-proctor-assets   # self-host the camera-monitoring files (Docker build)
"""
from __future__ import annotations

import argparse
import logging
import os


def main() -> None:
    parser = argparse.ArgumentParser(prog="hr_management", description="Kairoz HR Management")
    sub = parser.add_subparsers(dest="command")
    serve = sub.add_parser("serve", help="Run the web server (default).")
    for target in (parser, serve):
        target.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
        target.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
        target.add_argument("--reload", action="store_true", help="Auto-restart on code changes (development).")
    hr = sub.add_parser("create-hr", help="Create an HR user and print the temporary password.")
    hr.add_argument("--email", required=True)
    hr.add_argument("--name", required=True)
    hr.add_argument("--role", choices=["hr_admin", "hr", "admin"], default="hr_admin")
    adm = sub.add_parser("create-admin", help="Create an administrator (payroll, legal & compliance, accounts, logs).")
    adm.add_argument("--email", required=True)
    adm.add_argument("--name", required=True)
    sub.add_parser("seed-demo", help="Load demo data for local trials.")
    sub.add_parser("init-db", help="Create/upgrade tables and reference data.")
    sub.add_parser("download-face-models", help="Download the face check-in models (once per server).")
    runner = sub.add_parser("code-runner", help="Run the sandbox service for interview code (no secrets needed).")
    runner.add_argument("--host", default=os.getenv("HRM_CODE_RUNNER_HOST", "127.0.0.1"))
    runner.add_argument("--port", type=int, default=int(os.getenv("HRM_CODE_RUNNER_PORT", "8090")))
    sub.add_parser("ats-benchmark", help="Score the built-in calibration resumes and report band coverage.")
    sub.add_parser("download-proctor-assets", help="Download the camera-monitoring files to self-host them (Docker build).")
    args = parser.parse_args()
    logging.basicConfig(level=os.getenv("HRM_LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "code-runner":
        from .code_runner_server import serve

        serve(args.host, args.port)
        return

    if args.command == "download-proctor-assets":
        from .services.proctor_assets import download

        print(f"Camera-monitoring files ready in {download()}")
        return

    if args.command == "ats-benchmark":
        from .engines.ats_calibration import run_calibration_benchmark

        result = run_calibration_benchmark()
        print(f"\n  Cases: {result['case_count']}  roles: {result['role_count']}")
        print(f"  Within expected band: {result['band_coverage']:.0%}   mean error: {result['mean_absolute_error']} points")
        print(f"  Employer fit score ordered by quality: {result['employer_order_ok']:.0%} of roles\n")
        return

    if args.command == "download-face-models":
        from .services.face import download_models

        for name, path in download_models().items():
            print(f"  {name:<10} {path}")
        print("Face check-in models ready.")
        return

    if args.command == "create-admin":
        args.command, args.role = "create-hr", "admin"

    if args.command in {"create-hr", "seed-demo", "init-db"}:
        from . import db
        from .services.demo import seed_reference_data

        db.init_db()
        seed_reference_data()
        if args.command == "create-hr":
            from .services.accounts import create_account

            account, password = create_account(email=args.email, full_name=args.name, role=args.role)
            print(f"\nCreated {args.role} {account['user_id']} ({account['email']})\nTemporary password: {password}\n"
                  "The password must be changed at first sign-in.\n")
        elif args.command == "seed-demo":
            from .services.demo import seed_demo

            result = seed_demo()
            print(f"\nDemo data ready.\n  Admin    : {result['admin']['user_id']} / {result['admin']['password']}"
                  f"\n  HR admin : {result['hr']['user_id']} / {result['hr']['password']}")
            for emp in result["employees"]:
                print(f"  Employee : {emp['user_id']} / {emp['password']}  ({emp['name']})")
            print("  (existing demo users keep their passwords; demo employees use Welcome2026)\n")
        else:
            print("Database ready.")
        return

    import uvicorn

    print(f"\n  Kairoz HR Management running →  http://{args.host}:{args.port}\n")
    uvicorn.run("hr_management.web:create_app", factory=True, host=args.host, port=args.port, reload=args.reload,
                proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
