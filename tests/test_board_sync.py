"""The copilot and the Ticketboard app share one board: changes flow both ways."""
import http.client
import json
import threading

from copilot.data_store import DataStore

from board_app.server import make_server


def test_approved_action_is_persisted_for_the_board(sup):
    r = sup.handle("Mark APP-106 as blocked, waiting on the Orders API team")
    assert not sup.store.board_path.exists()            # nothing written before approval
    sup.approve(r.pending[0]["id"])
    board_view = DataStore(sup.settings)                 # what the Ticketboard process would load
    assert board_view.tickets["APP-106"]["status"] == "blocked"
    assert board_view.read_audit()[0]["source"] == "copilot"


def test_board_edit_changes_copilot_blockers(sup):
    assert "UNFINISHED_DEPENDENCY" in json.dumps(sup.handle("Run my morning standup").trace)
    board = DataStore(sup.settings)                       # another process finishes APP-101
    board.set_status("APP-101", "done")
    r = sup.handle("Run my morning standup")
    assert any(e["kind"] == "board_sync" for e in r.trace)
    assert not any("[UNFINISHED_DEPENDENCY]" in e["message"] for e in r.trace)


def test_reset_restores_seed(sup):
    sup.store.set_status("APP-104", "done")
    sup.store.reset_board()
    assert sup.store.tickets["APP-104"]["status"] == "in_progress"
    assert not sup.store.board_path.exists()


def _request(port, method, path, body=None, ctype="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    data = json.dumps(body).encode() if body is not None else None
    conn.request(method, path, body=data, headers={"Content-Type": ctype} if data else {})
    resp = conn.getresponse()
    return resp.status, json.loads(resp.read())


def test_board_server_api(sup):
    server = make_server(0, sup.settings)                 # port 0 = any free port
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        status, board = _request(port, "GET", "/api/board")
        assert status == 200 and len(board["tickets"]) == 15
        app105 = next(t for t in board["tickets"] if t["id"] == "APP-105")
        assert app105["dependencies"][0]["id"] == "APP-101"
        assert _request(port, "POST", "/api/tickets/APP-999/status", {"status": "done"})[0] == 404
        assert _request(port, "POST", "/api/tickets/APP-104/status", {"status": "yeeted"})[0] == 400
        assert _request(port, "POST", "/api/tickets/APP-104/status", {"status": "done"}, "text/plain")[0] == 415
        status, board = _request(port, "POST", "/api/tickets/APP-101/status", {"status": "done"})
        assert status == 200
        # the copilot sees the board's change on its next turn
        r = sup.handle("Run my morning standup")
        assert not any("[UNFINISHED_DEPENDENCY]" in e["message"] for e in r.trace)
        # and the board sees the copilot's approved comment
        r = sup.handle("comment on APP-104: CI fix incoming")
        sup.approve(r.pending[0]["id"])
        _, board = _request(port, "GET", "/api/board")
        app104 = next(t for t in board["tickets"] if t["id"] == "APP-104")
        assert app104["comments"][-1]["text"] == "CI fix incoming"
        assert board["activity"][0]["source"] == "copilot"
    finally:
        server.shutdown()
