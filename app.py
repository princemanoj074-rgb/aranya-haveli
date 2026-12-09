"""Aranya Haveli booking backend (Flask + SQLite)."""
import os, re, secrets, sqlite3
from datetime import date
from flask import Flask, jsonify, request, send_from_directory
from markupsafe import escape

app = Flask(__name__, static_folder="static", static_url_path="")
DB_PATH = os.environ.get("DB_PATH", "bookings.db")
ADMIN_KEY = os.environ.get("ADMIN_KEY", "change-me")

ROOMS = {  # id: (price per night in INR, max guests)
    "gar": (6500, 2),
    "sea": (12000, 3),
    "fam": (19500, 6),
    "roy": (24000, 4),
}


def db():
    con = sqlite3.connect(DB_PATH, isolation_level=None)  # manual transactions
    con.row_factory = sqlite3.Row
    return con


def init():
    con = db()
    con.execute(
        """CREATE TABLE IF NOT EXISTS bookings(
        id TEXT PRIMARY KEY, room TEXT NOT NULL, check_in TEXT NOT NULL,
        check_out TEXT NOT NULL, guests INTEGER NOT NULL, name TEXT NOT NULL,
        phone TEXT NOT NULL, email TEXT NOT NULL, total INTEGER NOT NULL,
        created TEXT DEFAULT CURRENT_TIMESTAMP)"""
    )
    con.close()


init()


def err(msg, code=400):
    return jsonify(error=msg), code


def public(r):
    return {"id": r["id"], "room": r["room"], "in": r["check_in"], "out": r["check_out"],
            "guests": r["guests"], "name": r["name"], "total": r["total"]}


def digits(s):
    return re.sub(r"\D", "", str(s or ""))


@app.get("/")
def home():
    return send_from_directory("static", "index.html")


@app.get("/api/availability")
def availability():
    """Only room + dates, no personal details."""
    con = db()
    rows = con.execute("SELECT room, check_in, check_out FROM bookings").fetchall()
    con.close()
    return jsonify(busy=[{"room": r["room"], "in": r["check_in"], "out": r["check_out"]} for r in rows])


@app.post("/api/bookings")
def create():
    d = request.get_json(silent=True) or {}
    room = d.get("room")
    if room not in ROOMS:
        return err("Unknown room.")
    try:
        a, b = date.fromisoformat(d.get("in")), date.fromisoformat(d.get("out"))
        guests = int(d.get("guests"))
    except (TypeError, ValueError):
        return err("Check the dates and guests.")
    nights = (b - a).days
    if a < date.today() or not 1 <= nights <= 30:
        return err("Choose future dates for 1 to 30 nights.")
    price, cap = ROOMS[room]
    if not 1 <= guests <= cap:
        return err(f"This room sleeps up to {cap} guests.")
    name = str(d.get("name", "")).strip()[:80]
    phone, email = digits(d.get("phone")), str(d.get("email", "")).strip()[:120]
    if len(name) < 2:
        return err("Enter your full name.")
    if len(phone) < 10:
        return err("Enter a 10-digit phone number.")
    if not re.match(r"^\S+@\S+\.\S+$", email):
        return err("Enter a valid email address.")
    sub = price * nights
    total = sub + (sub * 12 + 50) // 100
    bid = "AH" + secrets.token_hex(3).upper()
    con = db()
    try:
        con.execute("BEGIN IMMEDIATE")  # lock so two people cannot grab the same room
        clash = con.execute(
            "SELECT 1 FROM bookings WHERE room=? AND ? < check_out AND ? > check_in",
            (room, a.isoformat(), b.isoformat())).fetchone()
        if clash:
            con.execute("ROLLBACK")
            return err("Sorry, that room was just booked for these dates.", 409)
        con.execute("INSERT INTO bookings(id,room,check_in,check_out,guests,name,phone,email,total) VALUES(?,?,?,?,?,?,?,?,?)",
                    (bid, room, a.isoformat(), b.isoformat(), guests, name, phone, email, total))
        con.execute("COMMIT")
    finally:
        con.close()
    return jsonify(booking={"id": bid, "room": room, "in": a.isoformat(), "out": b.isoformat(),
                            "guests": guests, "name": name, "total": total}), 201


@app.post("/api/bookings/lookup")
def lookup():
    """Return bookings only when booking id AND phone both match."""
    items = (request.get_json(silent=True) or {}).get("items", [])[:20]
    con, out = db(), []
    for it in items:
        r = con.execute("SELECT * FROM bookings WHERE id=?", (str(it.get("id", "")).upper(),)).fetchone()
        if r and r["phone"] == digits(it.get("phone")):
            out.append(public(r))
    con.close()
    return jsonify(bookings=out)


@app.post("/api/bookings/<bid>/cancel")
def cancel(bid):
    phone = digits((request.get_json(silent=True) or {}).get("phone"))
    con = db()
    r = con.execute("SELECT phone FROM bookings WHERE id=?", (bid.upper(),)).fetchone()
    if not r or r["phone"] != phone:
        con.close()
        return err("Booking not found.", 404)
    con.execute("DELETE FROM bookings WHERE id=?", (bid.upper(),))
    con.close()
    return jsonify(ok=True)


@app.get("/admin")
def admin():
    """Staff view of all bookings: /admin?key=YOUR_ADMIN_KEY"""
    if not secrets.compare_digest(request.args.get("", ""), ADMIN_KEY):
        return "Not allowed", 403
    con = db()
    rows = con.execute("SELECT * FROM bookings ORDER BY check_in").fetchall()
    con.close()
    tr = "".join(
        f"<tr>{''.join(f'<td>{escape(r[c])}</td>' for c in ('id','room','check_in','check_out','guests','name','phone','email','total'))}</tr>"
        for r in rows)
    return ("<meta name=viewport content='width=device-width'><title>Bookings</title>"
            "<style>body{font:15px system-ui;margin:20px}td,th{border:1px solid #ccc;padding:6px 10px}table{border-collapse:collapse}</style>"
            f"<h2>All bookings ({len(rows)})</h2><div style='overflow-x:auto'><table><tr><th>ID<th>Room<th>In<th>Out<th>Guests<th>Name<th>Phone<th>Email<th>Total</tr>{tr}</table></div>")


if __name__ == "__main__":
    app.run(debug=True, port=5000)