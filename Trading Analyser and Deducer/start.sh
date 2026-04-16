#!/bin/bash
# AlgoEdge — start FastAPI backend + React frontend

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

echo "Starting FastAPI backend on :8000 ..."
python3 -m uvicorn api.main:app --reload --port 8000 &
BACKEND_PID=$!

echo "Starting React frontend on :5173 ..."
cd "$ROOT/frontend"
npm run dev &
FRONTEND_PID=$!

echo ""
echo "  Backend:  http://localhost:8000"
echo "  Frontend: http://localhost:5173"
echo ""
echo "Press Ctrl+C to stop both servers."

trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null; echo 'Stopped.'" INT
wait
