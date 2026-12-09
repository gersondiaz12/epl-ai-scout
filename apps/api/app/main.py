from fastapi import FastAPI

from app.routers import (
    clubs,
    in_form,
    me,
    operator,
    operator_archetypes,
    operator_identity,
    players,
    positions,
    reports,
    search,
    seasons,
)

app = FastAPI(title="EPL AI Scout API")
app.include_router(seasons.router)
app.include_router(clubs.router)
app.include_router(search.router)
app.include_router(players.router)
app.include_router(in_form.router)
app.include_router(positions.router)
app.include_router(me.router)
app.include_router(operator.router)
app.include_router(operator_identity.router)
app.include_router(operator_archetypes.router)
app.include_router(reports.router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
