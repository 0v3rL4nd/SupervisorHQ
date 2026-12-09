import uvicorn

if __name__ == "__main__":
    print("🚀 Avvio di SupervisorHQ come Servizio Web (FastAPI)...")
    uvicorn.run(
        "src.api.server:app",
        host="127.0.0.1",
        port=8000,
        reload=True,
        reload_excludes=["*.db*", "tokens/*", "*.log", "*.bak", "*.corrupted"],
    )