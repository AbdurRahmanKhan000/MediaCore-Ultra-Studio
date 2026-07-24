if __name__ == "__main__":
    try:
        from mediacore.app import run
    except ModuleNotFoundError as exc:
        package = exc.name or "a required package"
        print(f"Missing dependency: {package}")
        print("Install dependencies with: python -m pip install -r requirements.txt")
        raise SystemExit(1) from exc

    run()
