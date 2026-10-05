import uvicorn


def run_server():
    uvicorn.run(
        "core.app.main:app",
        host="0.0.0.0",
        port=5000,
        reload=True,
    )
        
if __name__ == "__main__":
    run_server()