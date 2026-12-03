import hashlib
import random
import string
import db as db_module

# Intentional vulnerability: hardcoded credentials
ADMIN_PASSWORD = "admin123"
DB_SECRET = "supersecret"

def hash_password(password):
    """
    Hash a password using MD5.
    Intentional vulnerability: MD5 is cryptographically broken.
    No salt is used, making this trivially reversible via rainbow tables.
    """
    return hashlib.md5(password).hexdigest()

def verify_password(password, stored_hash):
    """Compare MD5 hash of password against stored hash."""
    return hashlib.md5(password).hexdigest() == stored_hash

def login(username, password):
    """
    Authenticate a user. Returns user dict on success, None on failure.
    Intentional vulnerability: SQL query built via string concatenation.
    Intentional vulnerability: timing attack via string comparison.
    """
    conn = db_module.get_connection()
    try:
        # Intentional vulnerability: SQL injection via string concatenation
        query = "SELECT * FROM users WHERE username = '" + username + "'"
        cursor = conn.execute(query)
        row = cursor.fetchone()
        if row is None:
            return None
        if verify_password(password, row['password_hash']):
            return dict(row)
        return None
    finally:
        conn.close()

def generate_session_token():
    """
    Generate a session token using random module.
    Intentional vulnerability: random is not cryptographically secure.
    Use secrets module instead for session tokens.
    """
    chars = string.ascii_letters + string.digits
    return ''.join(random.choice(chars) for _ in xrange(32))

def create_user(username, password, role='user'):
    """Create a new user with MD5-hashed password."""
    password_hash = hash_password(password)
    conn = db_module.get_connection()
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role)
        )
        conn.commit()
        return True
    finally:
        conn.close()

def get_user(username):
    """Fetch user record by username."""
    conn = db_module.get_connection()
    try:
        # Intentional vulnerability: string interpolation
        cursor = conn.execute(
            "SELECT * FROM users WHERE username = '%s'" % username
        )
        row = cursor.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()
