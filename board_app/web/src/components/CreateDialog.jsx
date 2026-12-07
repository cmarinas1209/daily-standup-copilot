import { forwardRef, useImperativeHandle, useRef, useState } from "react";
import { api } from "../api.js";
import { useBoard } from "../board.js";

const blank = (me) => ({ title: "", description: "", type: "story", priority: "medium", assignee: me });

// Native <dialog>, opened with ref.current.open(). onCreated gets the server's response (board + "created" id).
const CreateDialog = forwardRef(function CreateDialog({ onCreated }, ref) {
  const data = useBoard();
  const dialog = useRef(null);
  const titleInput = useRef(null);
  const [form, setForm] = useState(() => blank(data.me));
  const [err, setErr] = useState("");
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));

  useImperativeHandle(ref, () => ({
    open() {
      setForm(blank(data.me));
      setErr("");
      dialog.current.showModal();
      titleInput.current.focus();
    },
  }), [data.me]);

  async function submit(e) {
    e.preventDefault();
    try {
      const d = await api("/api/tickets", {
        title: form.title.trim(), description: form.description.trim(),
        type: form.type, priority: form.priority, assignee: form.assignee,
      });
      dialog.current.close();
      onCreated(d);
    } catch (e2) { setErr(e2.message); }
  }

  return (
    <dialog className="create" ref={dialog} aria-label="Create issue">
      <form method="dialog" onSubmit={submit}>
        <h3>Create issue</h3>
        <label>Summary*<input ref={titleInput} required minLength={3} maxLength={150} placeholder="What needs to be done?"
                              value={form.title} onChange={set("title")} /></label>
        <label>Description<textarea maxLength={2000} rows={4} value={form.description} onChange={set("description")} /></label>
        <div className="create-row">
          <label>Type<select value={form.type} onChange={set("type")}>
            <option value="story">Story</option><option value="bug">Bug</option></select></label>
          <label>Priority<select value={form.priority} onChange={set("priority")}>
            <option value="high">High</option><option value="medium">Medium</option><option value="low">Low</option></select></label>
          <label>Assignee<select value={form.assignee} onChange={set("assignee")}>
            {data.team.map((m) => <option key={m.handle} value={m.handle}>{m.name}</option>)}</select></label>
        </div>
        <p className="create-err">{err}</p>
        <div className="create-actions">
          <button type="button" className="chip" onClick={() => dialog.current.close()}>Cancel</button>
          <button type="submit" className="btn-primary" style={{ marginTop: 0 }}>Create</button>
        </div>
      </form>
    </dialog>
  );
});

export default CreateDialog;
