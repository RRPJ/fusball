"""Operator tournament workflow and public spectator reads."""

from collections.abc import Callable
from datetime import datetime, timezone

from flask import Blueprint, jsonify, make_response, render_template, request
from flask.typing import ResponseReturnValue
from services.domain_models import TournamentFixtureRef
from services.phone_request_context import PhoneApiContext
from services.phone_validation import validate_match_payload
from services.store_contracts import BaseWriteStore, LifecycleConflict
from services.tournament_workflow import TournamentAction, TournamentNotFound
from services.tournaments import FORMATS


def create_tournaments_blueprint(ctx: PhoneApiContext, asset_version: str) -> Blueprint:
    bp = Blueprint("tournaments", __name__)

    def run(
        operation: Callable[[BaseWriteStore], ResponseReturnValue], *, public: bool = False
    ) -> ResponseReturnValue:
        if not public:
            denied = ctx.require_write_access()
            if denied is not None:
                return denied
        store, error = ctx.resolve_write_store()
        if error is not None:
            return error
        assert store is not None
        if store.uses_local_lock and not ctx.acquire_write_lock("tournament"):
            return jsonify({"error": "another writer is active; retry shortly"}), 409
        try:
            return operation(store)
        except TournamentNotFound:
            return jsonify({"error": "Tournament not found."}), 404
        except LifecycleConflict as exc:
            return jsonify({"error": str(exc)}), 409
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        finally:
            if store.uses_local_lock:
                ctx.release_write_lock()

    def actor_subject() -> str:
        actor = ctx.managed_actor()
        return actor.subject if actor is not None else "legacy:shared-credential"

    @bp.get("/api/tournaments/setup")
    def setup() -> ResponseReturnValue:
        return run(
            lambda store: jsonify(
                players=store.list_player_keys(),
                formats={
                    count: {"group": group, "knockout": knockout, "qualifiers": qualifiers}
                    for count, (group, knockout, qualifiers) in FORMATS.items()
                },
            )
        )

    @bp.get("/api/tournaments")
    def tournaments() -> ResponseReturnValue:
        return run(lambda store: jsonify(items=store.tournament_views()))

    @bp.post("/api/tournaments/preview")
    def preview() -> ResponseReturnValue:
        def create_preview(store: BaseWriteStore) -> ResponseReturnValue:
            payload = request.get_json(silent=True)
            if not isinstance(payload, dict):
                raise ValueError("Request body must be a JSON object.")
            return jsonify(store.preview_tournament(payload)), 201

        return run(create_preview)

    def change(tournament_id: str, action: TournamentAction) -> ResponseReturnValue:
        def apply(store: BaseWriteStore) -> ResponseReturnValue:
            if action == "cancel":
                payload = request.get_json(silent=True)
                if not isinstance(payload, dict) or payload.get("confirm") is not True:
                    raise ValueError("Explicitly confirm cancellation.")
            result = store.change_tournament(tournament_id, action, actor_subject())
            return ("", 204) if result is None else jsonify(result)

        return run(apply)

    @bp.post("/api/tournaments/<tournament_id>/confirm")
    def confirm(tournament_id: str) -> ResponseReturnValue:
        return change(tournament_id, "confirm")

    @bp.post("/api/tournaments/<tournament_id>/cancel")
    def cancel(tournament_id: str) -> ResponseReturnValue:
        return change(tournament_id, "cancel")

    @bp.delete("/api/tournaments/<tournament_id>/preview")
    def discard(tournament_id: str) -> ResponseReturnValue:
        return change(tournament_id, "discard")

    @bp.post("/api/tournaments/<tournament_id>/fixtures/<fixture_id>/result")
    def submit(tournament_id: str, fixture_id: str) -> ResponseReturnValue:
        def score(store: BaseWriteStore) -> ResponseReturnValue:
            key = request.headers.get("Idempotency-Key", "").strip()
            if not key or len(key) > 128:
                raise ValueError("Supply an Idempotency-Key of 1-128 characters.")
            team1, team2, score1, score2 = validate_match_payload(
                store, request.get_json(silent=True)
            )
            link: TournamentFixtureRef = {"tournament_id": tournament_id, "fixture_id": fixture_id}
            result = store.submit_match(
                team1,
                team2,
                score1,
                score2,
                source="tournament",
                actor_subject=actor_subject(),
                idempotency_key=key,
                tournament_fixture=link,
            )
            return jsonify(result), 201

        return run(score)

    def public_view(store: BaseWriteStore, tournament_id: str) -> dict[str, object]:
        views = store.tournament_views(tournament_id)
        if not views:
            raise TournamentNotFound(tournament_id)
        return views[0]

    @bp.get("/api/public/tournaments/<tournament_id>")
    def public_tournament(tournament_id: str) -> ResponseReturnValue:
        response = make_response(
            run(lambda store: jsonify(public_view(store, tournament_id)), public=True)
        )
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Cache-Control"] = "no-store"
        return response

    @bp.get("/tournaments/<tournament_id>")
    def spectator(tournament_id: str) -> ResponseReturnValue:
        def display(store: BaseWriteStore) -> ResponseReturnValue:
            view = public_view(store, tournament_id)
            updated_at = datetime.now(timezone.utc)
            return render_template(
                "tournament.html",
                tournament=view,
                updated_at_iso=updated_at.isoformat(),
                updated_at_display=updated_at.strftime("%Y-%m-%d %H:%M UTC"),
                asset_version=asset_version,
            )

        response = make_response(run(display, public=True))
        response.headers["Cache-Control"] = "no-store"
        return response

    return bp
