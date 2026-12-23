import http.server
import socketserver
import sqlite3
import json
import hashlib
import os
import razorpay
import cgi
import time
from datetime import datetime, timedelta

# Razorpay client
client = razorpay.Client(auth=("rzp_test_Sb2dBaPnpbC1Wk", "3jA2CYbTr2r4xkmbhZU0KoGs"))

PORT = 8082
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_NAME = os.path.join(BASE_DIR, "bus_pass.db")
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
os.chdir(os.path.dirname(__file__))
if not os.path.exists(UPLOAD_FOLDER):
    os.makedirs(UPLOAD_FOLDER)

# ================= DATABASE =================
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT,
            email TEXT UNIQUE,
            password_hash TEXT
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS buses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            bus_number TEXT,
            route_id INTEGER,
            driver_name TEXT
        )
    ''')












    cursor.execute('''
        CREATE TABLE IF NOT EXISTS pass_types (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type_name TEXT,
            validity_days INTEGER,
            price REAL
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS passes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            bus_id INTEGER,
            pass_type_id INTEGER,
            issue_date TEXT,
            expiry_date TEXT,
            status TEXT,
            category TEXT,
            route TEXT,
            age INTEGER,
            id_proof TEXT,
            photo TEXT,
            bonafide TEXT
        )
    ''')

    cursor.execute('''
        CREATE TABLE IF NOT EXISTS payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount REAL,
            payment_date TEXT,
            status TEXT
        )
    ''')

    # Optional: store daily pass extra info
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS daily_pass_details (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            pass_id INTEGER,
            applicant_name TEXT,
            aadhar_last4 TEXT,
            route TEXT
        )
    ''')

    # Migration: Add applicant_name to passes table if missing
    try:
        cursor.execute("ALTER TABLE passes ADD COLUMN applicant_name TEXT")
        conn.commit()
    except:
        pass

    # Migration: Add age column to passes table if missing
    try:
        cursor.execute("ALTER TABLE passes ADD COLUMN age INTEGER")
        conn.commit()
    except:
        pass

    # Migration: Add document columns
    for col in ["id_proof", "photo", "bonafide"]:
        try:
            cursor.execute(f"ALTER TABLE passes ADD COLUMN {col} TEXT")
            conn.commit()
        except:
            pass

    # Cleanup: Delete historical "General" records with no category (per user request)
    cursor.execute("DELETE FROM passes WHERE category IS NULL OR category = ''")
    conn.commit()

    # Insert default bus
    cursor.execute("SELECT COUNT(*) FROM buses")
    if cursor.fetchone()[0] == 0:
        cursor.execute("INSERT INTO buses (bus_number, route_id, driver_name) VALUES (?, ?, ?)", ('MH12AB1234', 1, 'Driver1'))

    # Insert pass types (Matching exactly with Database IDs to avoid breaking older passes)
    cursor.execute("INSERT OR IGNORE INTO pass_types (id, type_name, validity_days, price) VALUES (1, 'Daily', 1, 70)")
    cursor.execute("INSERT OR IGNORE INTO pass_types (id, type_name, validity_days, price) VALUES (2, 'Monthly', 30, 750)")
    cursor.execute("INSERT OR IGNORE INTO pass_types (id, type_name, validity_days, price) VALUES (3, 'Daily', 1, 150)")
    cursor.execute("INSERT OR IGNORE INTO pass_types (id, type_name, validity_days, price) VALUES (4, 'Monthly', 90, 2250)")
    cursor.execute("INSERT OR IGNORE INTO pass_types (id, type_name, validity_days, price) VALUES (5, 'Monthly', 180, 4500)")
    cursor.execute("INSERT OR IGNORE INTO pass_types (id, type_name, validity_days, price) VALUES (6, 'Monthly', 365, 9000)")

    # Seed admin user
    admin_email = "admin@buspass.com"
    admin_password = hash_password("admin123")
    cursor.execute("SELECT COUNT(*) FROM users WHERE email=?", (admin_email,))
    if cursor.fetchone()[0] == 0:
        cursor.execute("INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                       ("Admin", admin_email, admin_password))

    # 6️⃣ Routes Table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS routes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            route_number TEXT UNIQUE,
            description TEXT
        )
    """)

    standard_routes = [
        ("309", "Dehu Gaon -> Alandi (via Chikhali, Moshi)"),
        ("309A", "Dehu Gaon -> Alandi (alternate route)"),
        ("330", "Dehu Gaon -> Alandi (via Chikhali, Moshi)"),
        ("362", "Alandi -> YCM (via Moshi)"),
        ("323", "Chikhali -> PMC (via Moshi, Pimpri)"),
        ("326", "Pimpri -> Chikhali"),
        ("358B", "Chakan Ambethan Chowk -> Bhosari"),
        ("343A", "Bhosari -> Talegaon Dabhade (via Chakan side)")
    ]

    # Deduplicate existing routes if any (Fix for user-reported duplicates)
    cursor.execute("DELETE FROM routes WHERE id NOT IN (SELECT MIN(id) FROM routes GROUP BY route_number)")
    
    # Try to ensure UNIQUE constraint is enforced
    try:
        cursor.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_route_number ON routes(route_number)")
    except:
        pass # Index already exists or table is empty

    for r_num, desc in standard_routes:
        cursor.execute("INSERT OR IGNORE INTO routes (route_number, description) VALUES (?, ?)", (r_num, desc))

    # 7️⃣ Complaints Table (New)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS complaints (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            subject TEXT,
            message TEXT,
            status TEXT DEFAULT 'Open',
            created_at TEXT
        )
    """)

    # 8️⃣ Migration: ensure 'route' column exists in 'passes' table
    try:
        cursor.execute("ALTER TABLE passes ADD COLUMN route TEXT")
    except sqlite3.OperationalError:
        pass # Column already exists

    conn.commit()
    conn.close()


# ================= HASH =================
def hash_password(password):
    return hashlib.sha256(password.encode()).hexdigest()
 
 

# ================= HANDLER =================
class Handler(http.server.SimpleHTTPRequestHandler):
    
    def send_json(self, status, data):
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        if self.path.startswith("/uploads/"):
            filename = os.path.basename(self.path)
            file_path = os.path.join(UPLOAD_FOLDER, filename)
            print(f"DEBUG: Requesting file: {file_path}")
            if os.path.exists(file_path):
                self.send_response(200)
                # ... same MIME logic ...
                ext = file_path.lower()
                if ext.endswith(".pdf"): self.send_header("Content-Type", "application/pdf")
                elif ext.endswith((".jpg", ".jpeg")): self.send_header("Content-Type", "image/jpeg")
                elif ext.endswith(".png"): self.send_header("Content-Type", "image/png")
                else: self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                with open(file_path, 'rb') as f:
                    self.wfile.write(f.read())
                print(f"DEBUG: File served: {filename}")
                return
            else:
                print(f"DEBUG: File NOT FOUND: {file_path}")
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"File not found")
                return
        return super().do_GET()

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.end_headers()

    def do_POST(self):
        content_length = int(self.headers.get('Content-Length', 0))
        content_type = self.headers.get('Content-Type', '').lower()
        
        print(f"DEBUG POST: path={self.path}, type={content_type}, len={content_length}")

        # 1. Handle Multipart (File Uploads)
        if 'multipart/form-data' in content_type:
            try:
                print("DEBUG: Processing Multipart data...")
                form = cgi.FieldStorage(
                    fp=self.rfile, 
                    headers=self.headers, 
                    environ={'REQUEST_METHOD': 'POST', 'CONTENT_TYPE': self.headers['Content-Type']}
                )
                data = {}
                for key in form.keys():
                    if getattr(form[key], 'filename', None):
                        fileitem = form[key]
                        filename = os.path.basename(fileitem.filename)
                        save_name = f"{int(time.time())}_{filename}"
                        save_path = os.path.join(UPLOAD_FOLDER, save_name)
                        print(f"DEBUG: Saving {filename} -> {save_name}")
                        with open(save_path, 'wb') as f:
                            f.write(fileitem.file.read())
                        data[key] = save_name
                    else:
                        data[key] = form[key].value
                
                if self.path == "/verify_payment":
                    return self.verify_payment_logic(data)
                return self.send_json(404, {"error": f"Path {self.path} not supported for multipart"})
            except Exception as e:
                print(f"DEBUG MULTIPART ERROR: {e}")
                return self.send_json(500, {"error": f"Multipart parse error: {str(e)}"})

        # 2. Handle JSON
        try:
            raw_data = self.rfile.read(content_length).decode()
            if not raw_data:
                return self.send_json(400, {"error": "Empty POST body"})
            data = json.loads(raw_data)
        except json.JSONDecodeError as e:
            print(f"DEBUG JSON ERROR: {e} | Raw data: {raw_data[:100]}...")
            return self.send_json(400, {"error": f"Invalid JSON format: {str(e)}"})
        except Exception as e:
            print(f"DEBUG GENERAL POST ERROR: {e}")
            return self.send_json(400, {"error": f"POST Error: {str(e)}"})

        # ================= CREATE ORDER =================
        if self.path == "/create_order":
            try:
                print("CREATE ORDER DATA:", data)
                amount = data.get("amount")
                if not amount:
                    return self.send_json(400, {"error": "Missing amount"})
                order = client.order.create({
                    "amount": int(amount * 100),   # paise
                    "currency": "INR",
                    "payment_capture": 1
                })
                print("ORDER CREATED:", order)
                return self.send_json(200, order)
            except Exception as e:
                print("CREATE ORDER ERROR:", e)
                return self.send_json(500, {"error": str(e)})    
                
            
 

#---------------------------REGISTER---------------------------------#
        elif self.path == "/register":
            username = data.get("username")
            email = data.get("email")
            password = data.get("password")

            if not email or not password:
                return self.send_json(400, {"error": "Missing fields"})

            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()

            try:
                cursor.execute(
                    "INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)",
                    (username or email.split("@")[0], email, hash_password(password))
                )
                conn.commit()
                return self.send_json(200, {"message": "User registered"})
            except sqlite3.IntegrityError:
                return self.send_json(400, {"error": "Email already exists"})
            finally:
                conn.close()    
                
        elif self.path == "/login":
            email = data.get("email")
            password = data.get("password")

            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()

            cursor.execute("""
                SELECT id, username, email
                FROM users
                WHERE (email=? OR username=?) AND password_hash=?
            """, (email, email, hash_password(password)))

            user = cursor.fetchone()
            conn.close()

            if user:
                return self.send_json(200, {
                    "user_id": user[0],
                    "username": user[1],
                    "email": user[2]
                })
            else:
                return self.send_json(401, {"error": "Invalid credentials"})
 
#-------------------GET PASSES-------------------------------------------#
        elif self.path == "/get_passes":
            try:
                user_id = data.get("user_id")

                conn = sqlite3.connect(DB_NAME)
                cursor = conn.cursor()

                cursor.execute("""
                    SELECT
                        u.username,
                        p.issue_date,
                        p.expiry_date,
                        p.status,
                        b.bus_number, 
                        p.route,
                        t.type_name
                    FROM passes p
                    JOIN users u ON p.user_id = u.id
                    JOIN buses b ON p.bus_id = b.id
                    JOIN pass_types t ON p.pass_type_id = t.id
                    WHERE p.user_id=?
                """, (user_id,))

                rows = cursor.fetchall()
                conn.close()

                # Robust date calculation
                import datetime as dt
                today_str = dt.datetime.now().strftime("%Y-%m-%d")

                passes = []
                for row in rows:
                    uname, issue_date, exp_date, db_status, bus_num, route, type_name = row
                    
                    live_status = db_status or "PENDING"
                    
                    # Live Expiry Check
                    if exp_date:
                        try:
                            # String comparison works for YYYY-MM-DD
                            if exp_date < today_str:
                                live_status = "EXPIRED"
                        except Exception as e:
                            print(f"Date Check Error: {e}")

                    passes.append({
                        "name": uname,
                        "issue_date": issue_date,
                        "expiry_date": exp_date,
                        "status": live_status,
                        "bus": bus_num,
                        "route": route, 
                        "type": type_name
                    })

                return self.send_json(200, {"passes": passes})
            except Exception as e:
                print("GET_PASSES ERROR:", e)
                return self.send_json(500, {"error": str(e)})

        # ================= ADMIN ACTIONS =================
        elif self.path == "/admin/approve_pass":
            try:
                pass_id = data.get("pass_id")
                conn = sqlite3.connect(DB_NAME)
                cursor = conn.cursor()
                cursor.execute("UPDATE passes SET status='ACTIVE' WHERE id=?", (pass_id,))
                conn.commit()
                conn.close()
                return self.send_json(200, {"message": "Pass approved successfully"})
            except Exception as e:
                return self.send_json(500, {"error": str(e)})

        elif self.path == "/admin/reject_pass":
            try:
                pass_id = data.get("pass_id")
                conn = sqlite3.connect(DB_NAME)
                cursor = conn.cursor()
                cursor.execute("UPDATE passes SET status='REJECTED' WHERE id=?", (pass_id,))
                conn.commit()
                conn.close()
                return self.send_json(200, {"message": "Pass rejected"})
            except Exception as e:
                return self.send_json(500, {"error": str(e)})

        # ================= COMPLAINTS =================
        elif self.path == "/submit_complaint":
            try:
                user_id = data.get("user_id")
                subject = data.get("subject")
                message = data.get("message")
                import datetime
                now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

                conn = sqlite3.connect(DB_NAME)
                cursor = conn.cursor()
                cursor.execute("INSERT INTO complaints (user_id, subject, message, created_at) VALUES (?, ?, ?, ?)",
                             (user_id, subject, message, now))
                conn.commit()
                conn.close()
                return self.send_json(200, {"message": "Complaint submitted"})
            except Exception as e:
                return self.send_json(500, {"error": str(e)})



        elif self.path == "/admin/resolve_complaint":
            try:
                c_id = data.get("id")
                conn = sqlite3.connect(DB_NAME)
                cursor = conn.cursor()
                cursor.execute("UPDATE complaints SET status='Resolved' WHERE id=?", (c_id,))
                conn.commit()
                conn.close()
                return self.send_json(200, {"message": "Complaint marked as resolved"})
            except Exception as e:
                return self.send_json(500, {"error": str(e)})

        elif self.path == "/verify_payment":
            return self.verify_payment_logic(data)



    def verify_payment_logic(self, data):
        try:
            print(f"DEBUG: Verifying payment logic for user_id: {data.get('user_id')}")
            # 1️⃣ Verify Razorpay signature
            try:
                client.utility.verify_payment_signature({
                    'razorpay_order_id': data['razorpay_order_id'],
                    'razorpay_payment_id': data['razorpay_payment_id'],
                    'razorpay_signature': data['razorpay_signature']
                })
                print("DEBUG: Signature Verified")  
            except Exception as e:
                print(f"DEBUG: Signature Verification FAILED: {e}")
                # return self.send_json(400, {"error": "Payment verification failed: " + str(e)})
                # Continuing for simulation if needed, but let's be strict
                raise e
            
            # 2️⃣ Connect to DB
            conn = sqlite3.connect(DB_NAME)
            cursor = conn.cursor()

            user_id = data.get("user_id")
            bus_id = data.get("bus_id") or 1
            pass_type_id = int(data.get("pass_type_id"))
            amount = data.get("amount")

            # Map IDs to human-readable categories
            if pass_type_id in [1, 3]: category = "Daily"
            elif pass_type_id in [2, 4, 5, 6]: category = "Monthly"
            else: category = data.get("category") or "General"
            
            applicant_name = data.get("applicant_name")
            route = data.get("route")
            age = data.get("age")
            id_proof = data.get("id_proof")
            photo = data.get("photo")
            bonafide = data.get("bonafide")

            # 3️⃣ Get pass validity
            cursor.execute("SELECT validity_days FROM pass_types WHERE id=?", (pass_type_id,))
            row = cursor.fetchone()
            if not row:
                return self.send_json(400, {"error": "Invalid pass_type_id"})
            validity = row[0]
            
            import datetime
            issue_date = datetime.datetime.now()
            expiry_date = issue_date + datetime.timedelta(days=validity)
            status = "PENDING" 
            
            # 4️⃣ Insert pass
            cursor.execute("""
                INSERT INTO passes (user_id,bus_id,pass_type_id,issue_date,expiry_date,status,category,route,applicant_name,age,id_proof,photo,bonafide)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                user_id, bus_id, pass_type_id, 
                issue_date.strftime("%Y-%m-%d"), expiry_date.strftime("%Y-%m-%d"), 
                status, category, route, applicant_name, age, id_proof, photo, bonafide
            ))

            # 5️⃣ Insert payment
            cursor.execute("""
                INSERT INTO payments (user_id, amount, payment_date, status)
                VALUES (?, ?, ?, ?)
            """, (user_id, amount, issue_date.strftime("%Y-%m-%d"), "Paid"))

            conn.commit()
            conn.close()
            print(f"DEBUG: Pass created successfully for user {user_id}")
            return self.send_json(200, {"message": "Payment success & pass created"})

        except Exception as e:
            print("VERIFY ERROR:", e)
            return self.send_json(400, {"error": "Payment verification failed: " + str(e)})
      
    def do_GET(self):
        if self.path == '/favicon.ico':
            self.send_response(204)
            self.end_headers()
            return
        try:
            print(f"GET Request: {self.path}")
            if self.path == "/get_routes":
                try:
                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()
                    cursor.execute("SELECT route_number, description FROM routes ORDER BY id ASC")
                    routes = [{"number": r[0], "description": r[1]} for r in cursor.fetchall()]
                    conn.close()
                    return self.send_json(200, {"routes": routes})
                except Exception as e:
                    print("GET ROUTES ERROR:", e)
                    return self.send_json(500, {"error": str(e)})

            elif self.path.startswith("/get_pass/"):
                try:
                    user_id = int(self.path.split("/")[-1])

                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()
                    
                    cursor.execute("""
                        SELECT 
                            p.expiry_date,
                            p.route,
                            b.bus_number,
                            t.type_name
                        FROM passes p
                        LEFT JOIN buses b ON p.bus_id = b.id
                        LEFT JOIN pass_types t ON p.pass_type_id = t.id
                        WHERE p.user_id=?
                        ORDER BY p.expiry_date DESC 
                        LIMIT 1
                    """, (user_id,))

                    row = cursor.fetchone()
                    conn.close()

                    if row:
                        return self.send_json(200, {
                            "expiry_date": row[0],
                            "route": row[1],
                            "bus": row[2],
                            "type": row[3]
                        })
                    else:
                        return self.send_json(200, {})
                except Exception as e:
                    print("GET PASS ERROR:", e)
                    return self.send_json(400, {"error": "Invalid request"})

            elif self.path == "/admin/get_complaints":
                try:
                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()
                    cursor.execute("""
                        SELECT c.id, u.username, c.subject, c.message, c.status, c.created_at 
                        FROM complaints c 
                        JOIN users u ON c.user_id = u.id 
                        ORDER BY c.id DESC
                    """)
                    rows = cursor.fetchall()
                    complaints = [{"id": r[0], "username": r[1], "subject": r[2], "message": r[3], "status": r[4], "date": r[5]} for r in rows]
                    conn.close()
                    return self.send_json(200, {"complaints": complaints})
                except Exception as e:
                    return self.send_json(500, {"error": str(e)})

            # ================= ADMIN REPORT =================
            elif self.path == "/admin/report":
                try:
                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()

                    # Total users (exclude admin)
                    cursor.execute("SELECT COUNT(*) FROM users WHERE email != 'admin@buspass.com'")
                    total_users = cursor.fetchone()[0]

                    # Total passes
                    cursor.execute("SELECT COUNT(*) FROM passes")
                    total_passes = cursor.fetchone()[0]

                    # Active passes
                    import datetime
                    today = datetime.datetime.now().strftime("%Y-%m-%d")
                    cursor.execute("SELECT COUNT(*) FROM passes WHERE expiry_date >= ?", (today,))
                    active_passes = cursor.fetchone()[0]

                    # Expired passes
                    expired_passes = total_passes - active_passes

                    # Total revenue
                    cursor.execute("SELECT COALESCE(SUM(amount), 0) FROM payments WHERE status='Paid'")
                    total_revenue = cursor.fetchone()[0]

                    # Breakdown by category
                    cursor.execute("SELECT category, COUNT(*) FROM passes GROUP BY category")
                    breakdown = {row[0]: row[1] for row in cursor.fetchall()}

                    # All users
                    cursor.execute("SELECT id, username, email FROM users WHERE email != 'admin@buspass.com' ORDER BY id DESC")
                    all_users = [{"id": row[0], "username": row[1], "email": row[2]} for row in cursor.fetchall()]

                    # All passes
                    cursor.execute("""
                        SELECT u.username, u.email, p.category, p.route, p.status, p.issue_date, p.expiry_date, p.id, p.applicant_name, p.age, p.id_proof, p.photo, p.bonafide
                        FROM passes p
                        JOIN users u ON p.user_id = u.id
                        ORDER BY p.id DESC
                    """)
                    all_passes = []
                    for row in cursor.fetchall():
                        db_status = row[4]
                        exp = row[6]
                        
                        live_status = db_status
                        if db_status == 'ACTIVE' and exp < today:
                            live_status = "EXPIRED"

                        all_passes.append({
                            "id": row[7],
                            "username": row[0],
                            "email": row[1],
                            "category": row[2],
                            "route": row[3],
                            "status": live_status,
                            "issue_date": row[5],
                            "expiry_date": row[6],
                            "applicant_name": row[8] or "N/A",
                            "age": row[9] or "N/A",
                            "docs": {
                                "id_proof": row[10] or "N/A",
                                "photo": row[11] or "N/A",
                                "bonafide": row[12] or "N/A"
                            }
                        })

                    # All payments
                    cursor.execute("""
                        SELECT u.username, p.amount, p.payment_date, p.status
                        FROM payments p
                        JOIN users u ON p.user_id = u.id
                        ORDER BY p.id DESC
                    """)
                    all_payments = [{"username": row[0], "amount": row[1], "payment_date": row[2], "status": row[3]} for row in cursor.fetchall()]

                    # All routes (New)
                    cursor.execute("SELECT route_number, description FROM routes ORDER BY id ASC")
                    all_routes = [{"number": r[0], "description": r[1]} for r in cursor.fetchall()]

                    # --- ANALYTICS DATA ---
                    
                    # 1. Revenue Trends (Last 30 days)
                    revenue_trends = []
                    for i in range(29, -1, -1):
                        date_str = (datetime.datetime.now() - datetime.timedelta(days=i)).strftime("%Y-%m-%d")
                        cursor.execute("SELECT SUM(amount) FROM payments WHERE payment_date = ? AND status='Paid'", (date_str,))
                        daily_total = cursor.fetchone()[0] or 0
                        revenue_trends.append({"date": date_str, "amount": daily_total})

                    # 2. Route Popularity
                    cursor.execute("SELECT route, COUNT(*) FROM passes GROUP BY route")
                    route_counts = {row[0] or "Unknown": row[1] for row in cursor.fetchall()}

                    # 3. Category Distribution
                    cursor.execute("SELECT category, COUNT(*) FROM passes GROUP BY category")
                    cat_dist = {row[0] or "General": row[1] for row in cursor.fetchall()}

                    conn.close()

                    return self.send_json(200, {
                        "total_users": total_users,
                        "total_passes": total_passes,
                        "active_passes": active_passes,
                        "expired_passes": expired_passes,
                        "total_revenue": total_revenue,
                        "breakdown": breakdown,
                        "all_users": all_users,
                        "all_passes": all_passes,
                        "all_payments": all_payments,
                        "all_routes": all_routes,
                        "analytics": {
                            "revenue_trends": revenue_trends,
                            "route_counts": route_counts,
                            "category_distribution": cat_dist
                        }
                    })
                except Exception as e:
                    import traceback
                    traceback.print_exc()
                    print("ADMIN REPORT ERROR:", e)
                    return self.send_json(500, {"error": str(e)})

            elif self.path == "/admin/export_passes_csv":
                try:
                    conn = sqlite3.connect(DB_NAME)
                    cursor = conn.cursor()
                    # Join with routes table to get full description
                    cursor.execute("""
                        SELECT p.id, u.username, u.email, p.applicant_name, p.category, 
                               p.route, r.description, p.issue_date, p.expiry_date, p.status, p.age, p.id_proof, p.photo, p.bonafide
                        FROM passes p 
                        JOIN users u ON p.user_id = u.id 
                        LEFT JOIN routes r ON p.route = r.route_number
                        ORDER BY p.id DESC
                    """)
                    rows = cursor.fetchall()
                    conn.close()

                    def format_date(d_str):
                        try:
                            # Try to convert YYYY-MM-DD to DD-MM-YYYY for Excel
                            import datetime
                            dt = datetime.datetime.strptime(d_str, "%Y-%m-%d")
                            return dt.strftime("%d-%m-%Y")
                        except:
                            return d_str

                    # Process rows for Excel beauty
                    processed_rows = []
                    for r in rows:
                        p_id, uname, email, applicant, cat, r_num, r_desc, i_date, e_date, status, age, idp, pho, bon = r
                        
                        # Clean values (replace None with empty string)
                        p_id = p_id or ""
                        uname = uname or "N/A"
                        email = email or ""
                        applicant = applicant or uname # Fallback to username
                        cat = cat or ""
                        status = status or "PENDING"
                        
                        # Unify Route Information
                        route_info = ""
                        if r_num and r_desc:
                            route_info = f"{r_num} - {r_desc}"
                        elif r_num:
                            route_info = r_num
                        elif r_desc:
                            route_info = r_desc
                        else:
                            route_info = "N/A"
                        
                        processed_rows.append([
                            str(p_id), 
                            str(uname), 
                            str(email), 
                            str(applicant), 
                            str(cat), 
                            str(route_info), 
                            str(format_date(i_date)), 
                            str(format_date(e_date)), 
                            str(status),
                            str(age or "N/A"),
                            str(idp or "N/A"),
                            str(pho or "N/A"),
                            str(bon or "N/A")
                        ])

                    import io
                    import csv
                    output = io.StringIO()
                    # Use QUOTE_ALL for maximum safety in Excel
                    writer = csv.writer(output, quoting=csv.QUOTE_ALL)
                    writer.writerow(['Pass ID', 'Username', 'Email', 'Applicant Name', 'Category', 'Route Information', 'Issue Date', 'Expiry Date', 'Status', 'Age', 'ID Proof', 'Photo', 'Bonafide'])
                    writer.writerows(processed_rows)

                    # Prepend UTF-8 BOM (Byte Order Mark) for Excel
                    bom = b'\xef\xbb\xbf'
                    csv_content = bom + output.getvalue().encode('utf-8')

                    self.send_response(200)
                    self.send_header('Content-Type', 'text/csv; charset=utf-8')
                    self.send_header('Content-Disposition', 'attachment; filename=bus_passes_report.csv')
                    self.end_headers()
                    self.wfile.write(csv_content)
                    return
                except Exception as e:
                    return self.send_json(500, {"error": str(e)})

            # fallback to default file handling
            print(f"Serving static file: {self.path}")
            return http.server.SimpleHTTPRequestHandler.do_GET(self)
        except Exception as e:
            import traceback
            print("FATAL ERROR IN do_GET:")
            traceback.print_exc()
            self.send_json(500, {"error": "Fatal server error"})


# ================= RUN SERVER =================
if __name__ == "__main__":
    init_db()
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.ThreadingTCPServer(("0.0.0.0", PORT), Handler) as server:
        print(f"Server running at http://localhost:{PORT}")
        server.serve_forever()
