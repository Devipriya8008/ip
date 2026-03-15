from flask import Flask, request, jsonify
from ai_pipeline import predict_all
from db_config import get_connection
import jwt
from functools import wraps
from datetime import datetime, timedelta
from flask import render_template

app = Flask(__name__)
app.config["SECRET_KEY"] = "supersecretkey123"


def token_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):

        token = request.headers.get("Authorization")

        if not token:
            return jsonify({"error": "Token missing"}), 401

        try:
            token = token.split(" ")[1]  # Remove "Bearer"
            data = jwt.decode(token, app.config["SECRET_KEY"], algorithms=["HS256"])
            request.user = data
        except:
            return jsonify({"error": "Invalid or expired token"}), 401

        return f(*args, **kwargs)

    return decorated

@app.route("/")
def home():
    return "AI Ticket Orchestration API is running"


@app.route("/predict", methods=["POST"])
def predict():
    try:
        data = request.get_json()

        if not data or "message" not in data:
            return jsonify({"error": "Message field is required"}), 400

        user_text = data["message"]

        # 🔹 AI Prediction
        result = predict_all(user_text)
        issue_type = result["intent"]
        priority = result["priority"]

        summary = f"{issue_type} issue: {user_text[:50]}"
        customer_id = 1  # Static for now

        conn = get_connection()
        cursor = conn.cursor()

        # 1️⃣ Insert ticket
        insert_query = """
            INSERT INTO tickets (customer_id, issue_type, priority, summary, status)
            VALUES (%s, %s, %s, %s, %s)
        """
        cursor.execute(insert_query, (customer_id, issue_type, priority, summary, "Open"))
        conn.commit()

        # Get inserted ticket id safely
        cursor.execute("SELECT LAST_INSERT_ID()")
        ticket_id = cursor.fetchone()[0]

        # 2️⃣ Select best agent (skill match + lowest workload)
        select_agent_query = """
            SELECT agent_id, current_workload
            FROM agents
            WHERE LOWER(skill) = LOWER(%s) AND is_active = TRUE
            ORDER BY current_workload ASC
            LIMIT 1
        """
        cursor.execute(select_agent_query, (issue_type,))
        agent = cursor.fetchone()

        assigned_agent_id = None

        if agent:
            agent_id = agent[0]
            workload = agent[1]
            assigned_agent_id = agent_id

            # 3️⃣ Assign ticket to agent
            update_ticket_query = """
                UPDATE tickets
                SET agent_id = %s
                WHERE ticket_id = %s
            """
            cursor.execute(update_ticket_query, (agent_id, ticket_id))

            # 4️⃣ Increase workload
            update_workload_query = """
                UPDATE agents
                SET current_workload = %s
                WHERE agent_id = %s
            """
            cursor.execute(update_workload_query, (workload + 1, agent_id))

            conn.commit()

        cursor.close()
        conn.close()

        return jsonify({
            "ticket_id": ticket_id,
            "intent": issue_type,
            "priority": priority,
            "assigned_agent": assigned_agent_id
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route("/agent/<int:agent_id>/tickets", methods=["GET"])
@token_required
def get_agent_tickets(agent_id):

    if request.user["role"] != "Agent":
        return jsonify({"error": "Access denied"}), 403

    if request.user["agent_id"] != agent_id:
        return jsonify({"error": "You can only view your own tickets"}), 403

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    query = """
        SELECT ticket_id, issue_type, priority, summary, status
        FROM tickets
        WHERE agent_id = %s
    """
    cursor.execute(query, (agent_id,))
    tickets = cursor.fetchall()

    cursor.close()
    conn.close()

    return jsonify(tickets)

@app.route("/ticket/<int:ticket_id>", methods=["GET"])
def get_ticket(ticket_id):

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    query = "SELECT * FROM tickets WHERE ticket_id = %s"
    cursor.execute(query, (ticket_id,))
    ticket = cursor.fetchone()

    cursor.close()
    conn.close()

    if ticket:
        return jsonify(ticket)
    else:
        return jsonify({"error": "Ticket not found"}), 404
@app.route("/ticket/<int:ticket_id>/update", methods=["PUT"])
def update_ticket(ticket_id):

    data = request.get_json()

    if "status" not in data:
        return jsonify({"error": "Status field is required"}), 400

    new_status = data["status"]

    conn = get_connection()
    cursor = conn.cursor()

    query = """
        UPDATE tickets
        SET status = %s
        WHERE ticket_id = %s
    """

    cursor.execute(query, (new_status, ticket_id))
    conn.commit()

    cursor.close()
    conn.close()

    return jsonify({"message": "Ticket updated successfully"})

from datetime import datetime, timedelta

@app.route("/sla/check", methods=["GET"])
def check_sla():

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    # Get all open or in-progress tickets
    query = """
        SELECT ticket_id, priority, status, created_time
        FROM tickets
        WHERE status != 'Resolved'
    """
    cursor.execute(query)
    tickets = cursor.fetchall()

    breached_tickets = []

    for ticket in tickets:
        created_time = ticket["created_time"]
        priority = ticket["priority"]

        if priority == "High":
            sla_hours = 4
        elif priority == "Medium":
            sla_hours = 12
        else:
            sla_hours = 24

        time_limit = created_time + timedelta(hours=sla_hours)

        if datetime.now() > time_limit:
            breached_tickets.append(ticket["ticket_id"])

            update_query = """
                UPDATE tickets
                SET status = 'SLA Breached'
                WHERE ticket_id = %s
            """
            cursor.execute(update_query, (ticket["ticket_id"],))



    cursor.close()
    conn.close()

    return jsonify({
        "sla_breached_tickets": breached_tickets
    })
@app.route("/analytics/overview", methods=["GET"])
@token_required
def analytics_overview():

    if request.user["role"] != "Manager":
        return jsonify({"error": "Access denied"}), 403

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    # Total tickets
    cursor.execute("SELECT COUNT(*) AS total FROM tickets")
    total = cursor.fetchone()["total"]

    # Resolved tickets
    cursor.execute("SELECT COUNT(*) AS resolved FROM tickets WHERE status = 'Resolved'")
    resolved = cursor.fetchone()["resolved"]

    # Pending tickets
    cursor.execute("SELECT COUNT(*) AS pending FROM tickets WHERE status != 'Resolved'")
    pending = cursor.fetchone()["pending"]

    # SLA breached
    cursor.execute("SELECT COUNT(*) AS breached FROM tickets WHERE status = 'SLA Breached'")
    breached = cursor.fetchone()["breached"]

    cursor.close()
    conn.close()

    return jsonify({
        "total_tickets": total,
        "resolved_tickets": resolved,
        "pending_tickets": pending,
        "sla_breached_tickets": breached
    })
@app.route("/analytics/agents", methods=["GET"])
def agent_performance():

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    query = """
        SELECT a.agent_id, a.agent_name,
               COUNT(t.ticket_id) AS tickets_handled
        FROM agents a
        LEFT JOIN tickets t ON a.agent_id = t.agent_id
        GROUP BY a.agent_id, a.agent_name
    """

    cursor.execute(query)
    data = cursor.fetchall()

    cursor.close()
    conn.close()

    return jsonify(data)
@app.route("/login-page")
def login_page():
    return render_template("login.html")

@app.route("/agent-dashboard")
def agent_dashboard_page():
    return render_template("agent_dashboard.html")

@app.route("/manager-dashboard")
def manager_dashboard_page():
    return render_template("manager_dashboard.html")

@app.route("/customer-page")
def customer_page():
    return render_template("customer.html")

@app.route("/login", methods=["POST"])
def login():

    data = request.get_json()

    if "email" not in data or "password" not in data:
        return jsonify({"error": "Email and password required"}), 400

    email = data["email"]
    password = data["password"]

    conn = get_connection()
    cursor = conn.cursor(dictionary=True)

    query = """
        SELECT agent_id, agent_name, role
        FROM agents
        WHERE email = %s AND password = %s
    """
    cursor.execute(query, (email, password))
    user = cursor.fetchone()

    cursor.close()
    conn.close()

    if not user:
        return jsonify({"error": "Invalid credentials"}), 401

    # 🔐 Create JWT token
    token = jwt.encode({
        "agent_id": user["agent_id"],
        "role": user["role"],
        "exp": datetime.utcnow() + timedelta(hours=2)
    }, app.config["SECRET_KEY"], algorithm="HS256")

    return jsonify({
        "message": "Login successful",
        "token": token
    })


# 🚀 START FLASK SERVER
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
