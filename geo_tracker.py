from flask import Flask, render_template, request, jsonify, redirect, url_for, flash, session
import sqlite3
import smtplib
import requests
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
import math
import threading
import time
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = 'geo-tracker-secret-123'

# Configuration
class Config:
    # Safe zone coordinates (set your safe zone here)
    SAFE_ZONE_LAT = 40.7128  # New York City latitude
    SAFE_ZONE_LNG = -74.0060  # New York City longitude
    SAFE_ZONE_RADIUS = 500  # meters
    
    # Email configuration
    SMTP_SERVER = "smtp.gmail.com"
    SMTP_PORT = 587
    EMAIL_USERNAME = os.getenv('EMAIL_USERNAME', 'your-email@gmail.com')
    EMAIL_PASSWORD = os.getenv('EMAIL_PASSWORD', 'your-app-password')
    
    # SMS configuration (using Twilio)
    TWILIO_ACCOUNT_SID = os.getenv('TWILIO_ACCOUNT_SID', '')
    TWILIO_AUTH_TOKEN = os.getenv('TWILIO_AUTH_TOKEN', '')
    TWILIO_PHONE_NUMBER = os.getenv('TWILIO_PHONE_NUMBER', '')

# Initialize database
def init_db():
    conn = sqlite3.connect('geo_tracking.db')
    c = conn.cursor()
    
    # Patients table
    c.execute('''
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            safe_zone_lat REAL DEFAULT 40.7128,
            safe_zone_lng REAL DEFAULT -74.0060,
            safe_zone_radius INTEGER DEFAULT 500
        )
    ''')
    
    # Caretakers table
    c.execute('''
        CREATE TABLE IF NOT EXISTS caretakers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT NOT NULL
        )
    ''')
    
    # Patient-Caretaker relationships
    c.execute('''
        CREATE TABLE IF NOT EXISTS patient_caretaker (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER,
            caretaker_id INTEGER,
            FOREIGN KEY (patient_id) REFERENCES patients (id),
            FOREIGN KEY (caretaker_id) REFERENCES caretakers (id)
        )
    ''')
    
    # Location history
    c.execute('''
        CREATE TABLE IF NOT EXISTS location_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_outside_zone BOOLEAN DEFAULT FALSE,
            FOREIGN KEY (patient_id) REFERENCES patients (id)
        )
    ''')
    
    # Alerts table
    c.execute('''
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            patient_id INTEGER,
            caretaker_id INTEGER,
            alert_type TEXT NOT NULL,
            message TEXT NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_sent BOOLEAN DEFAULT FALSE,
            FOREIGN KEY (patient_id) REFERENCES patients (id),
            FOREIGN KEY (caretaker_id) REFERENCES caretakers (id)
        )
    ''')
    
    conn.commit()
    conn.close()

# Database helper
def get_db_connection():
    conn = sqlite3.connect('geo_tracking.db')
    conn.row_factory = sqlite3.Row
    return conn

# Helper functions
def calculate_distance(lat1, lon1, lat2, lon2):
    """Calculate distance between two coordinates in meters using Haversine formula"""
    R = 6371000  # Earth's radius in meters
    
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)
    
    a = (math.sin(delta_lat / 2) * math.sin(delta_lat / 2) +
         math.cos(lat1_rad) * math.cos(lat2_rad) *
         math.sin(delta_lon / 2) * math.sin(delta_lon / 2))
    
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    distance = R * c
    
    return distance

def is_within_safe_zone(patient_lat, patient_lng, safe_lat, safe_lng, radius):
    """Check if patient is within safe zone"""
    distance = calculate_distance(patient_lat, patient_lng, safe_lat, safe_lng)
    return distance <= radius

def send_email_alert(caretaker_email, patient_name, patient_location, distance):
    """Send email alert to caretaker"""
    try:
        message = MIMEMultipart()
        message['From'] = Config.EMAIL_USERNAME
        message['To'] = caretaker_email
        message['Subject'] = f"🚨 Patient Safety Alert - {patient_name}"
        
        body = f"""
        SAFETY ALERT
        
        Patient {patient_name} has left the safe zone!
        
        Details:
        - Patient: {patient_name}
        - Current Location: {patient_location}
        - Distance from safe zone: {distance:.0f} meters
        - Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
        
        Please check on the patient immediately.
        
        This is an automated alert from GeoGuard Tracking System.
        """
        
        message.attach(MIMEText(body, 'plain'))
        
        server = smtplib.SMTP(Config.SMTP_SERVER, Config.SMTP_PORT)
        server.starttls()
        server.login(Config.EMAIL_USERNAME, Config.EMAIL_PASSWORD)
        server.send_message(message)
        server.quit()
        
        print(f"Email alert sent to {caretaker_email}")
        return True
    except Exception as e:
        print(f"Failed to send email: {e}")
        return False

def send_sms_alert(caretaker_phone, patient_name, patient_location, distance):
    """Send SMS alert using Twilio"""
    try:
        if not all([Config.TWILIO_ACCOUNT_SID, Config.TWILIO_AUTH_TOKEN, Config.TWILIO_PHONE_NUMBER]):
            print("Twilio credentials not configured")
            return False
            
        from twilio.rest import Client
        
        client = Client(Config.TWILIO_ACCOUNT_SID, Config.TWILIO_AUTH_TOKEN)
        
        message = client.messages.create(
            body=f"🚨 ALERT: {patient_name} left safe zone! Location: {patient_location}. Distance: {distance:.0f}m. Check immediately!",
            from_=Config.TWILIO_PHONE_NUMBER,
            to=caretaker_phone
        )
        
        print(f"SMS alert sent to {caretaker_phone}")
        return True
    except Exception as e:
        print(f"Failed to send SMS: {e}")
        return False

def create_alert(patient_id, caretaker_id, alert_type, message):
    """Create alert in database"""
    conn = get_db_connection()
    conn.execute(
        'INSERT INTO alerts (patient_id, caretaker_id, alert_type, message) VALUES (?, ?, ?, ?)',
        (patient_id, caretaker_id, alert_type, message)
    )
    conn.commit()
    conn.close()

def check_location_and_alert(patient_id, latitude, longitude):
    """Check if patient is outside safe zone and send alerts"""
    conn = get_db_connection()
    
    # Get patient details and safe zone
    patient = conn.execute(
        'SELECT * FROM patients WHERE id = ?', (patient_id,)
    ).fetchone()
    
    if not patient:
        conn.close()
        return
    
    safe_lat = patient['safe_zone_lat'] or Config.SAFE_ZONE_LAT
    safe_lng = patient['safe_zone_lng'] or Config.SAFE_ZONE_LNG
    safe_radius = patient['safe_zone_radius'] or Config.SAFE_ZONE_RADIUS
    
    # Calculate distance from safe zone
    distance = calculate_distance(latitude, longitude, safe_lat, safe_lng)
    is_outside = distance > safe_radius
    
    # Save location to history
    conn.execute(
        '''INSERT INTO location_history 
           (patient_id, latitude, longitude, is_outside_zone) 
           VALUES (?, ?, ?, ?)''',
        (patient_id, latitude, longitude, is_outside)
    )
    
    # If outside safe zone, send alerts to all caretakers
    if is_outside:
        caretakers = conn.execute('''
            SELECT c.* FROM caretakers c
            JOIN patient_caretaker pc ON c.id = pc.caretaker_id
            WHERE pc.patient_id = ?
        ''', (patient_id,)).fetchall()
        
        location_str = f"Lat: {latitude:.4f}, Lng: {longitude:.4f}"
        
        for caretaker in caretakers:
            alert_message = f"Patient {patient['name']} is {distance:.0f}m outside safe zone at {location_str}"
            
            # Create alert record
            create_alert(patient_id, caretaker['id'], 'zone_breach', alert_message)
            
            # Send email alert
            if caretaker['email']:
                send_email_alert(caretaker['email'], patient['name'], location_str, distance)
            
            # Send SMS alert
            if caretaker['phone']:
                send_sms_alert(caretaker['phone'], patient['name'], location_str, distance)
    
    conn.commit()
    conn.close()
    
    return {
        'is_outside_zone': is_outside,
        'distance_from_safe_zone': distance,
        'safe_zone_radius': safe_radius
    }

# Routes
@app.route('/')
def index():
    if 'user_id' in session:
        if session['role'] == 'patient':
            return redirect(url_for('patient_dashboard'))
        else:
            return redirect(url_for('caretaker_dashboard'))
    
    return render_template('geo_index.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        name = request.form['name']
        email = request.form.get('email')
        phone = request.form.get('phone')
        
        conn = get_db_connection()
        
        # Check if username exists
        existing_user = conn.execute(
            'SELECT id FROM patients WHERE username = ? UNION SELECT id FROM caretakers WHERE username = ?',
            (username, username)
        ).fetchone()
        
        if existing_user:
            flash('Username already exists!')
            return redirect(url_for('register'))
        
        if role == 'patient':
            conn.execute(
                'INSERT INTO patients (username, password, name, email, phone) VALUES (?, ?, ?, ?, ?)',
                (username, password, name, email, phone)
            )
        else:
            conn.execute(
                'INSERT INTO caretakers (username, password, name, email, phone) VALUES (?, ?, ?, ?, ?)',
                (username, password, name, email, phone)
            )
        
        conn.commit()
        conn.close()
        
        flash('Registration successful! Please login.')
        return redirect(url_for('login'))
    
    return render_template('geo_register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        conn = get_db_connection()
        
        # Check patients table
        user = conn.execute(
            'SELECT *, "patient" as role FROM patients WHERE username = ? AND password = ?',
            (username, password)
        ).fetchone()
        
        # If not found, check caretakers table
        if not user:
            user = conn.execute(
                'SELECT *, "caretaker" as role FROM caretakers WHERE username = ? AND password = ?',
                (username, password)
            ).fetchone()
        
        conn.close()
        
        if user:
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            session['name'] = user['name']
            flash('Login successful!')
            return redirect(url_for('index'))
        else:
            flash('Invalid username or password!')
    
    return render_template('geo_login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('You have been logged out.')
    return redirect(url_for('index'))

@app.route('/patient/dashboard')
def patient_dashboard():
    if 'user_id' not in session or session['role'] != 'patient':
        flash('Access denied.')
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    patient = conn.execute(
        'SELECT * FROM patients WHERE id = ?', (session['user_id'],)
    ).fetchone()
    
    # Get recent locations
    locations = conn.execute(
        'SELECT * FROM location_history WHERE patient_id = ? ORDER BY timestamp DESC LIMIT 10',
        (session['user_id'],)
    ).fetchall()
    
    # Get caretakers
    caretakers = conn.execute('''
        SELECT c.* FROM caretakers c
        JOIN patient_caretaker pc ON c.id = pc.caretaker_id
        WHERE pc.patient_id = ?
    ''', (session['user_id'],)).fetchall()
    
    conn.close()
    
    return render_template('geo_patient_dashboard.html', 
                         patient=patient, 
                         locations=locations,
                         caretakers=caretakers)

@app.route('/caretaker/dashboard')
def caretaker_dashboard():
    if 'user_id' not in session or session['role'] != 'caretaker':
        flash('Access denied.')
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    
    # Get assigned patients
    patients = conn.execute('''
        SELECT p.*, 
               (SELECT is_outside_zone FROM location_history 
                WHERE patient_id = p.id 
                ORDER BY timestamp DESC LIMIT 1) as current_status
        FROM patients p
        JOIN patient_caretaker pc ON p.id = pc.patient_id
        WHERE pc.caretaker_id = ?
    ''', (session['user_id'],)).fetchall()
    
    # Get recent alerts
    alerts = conn.execute('''
        SELECT a.*, p.name as patient_name 
        FROM alerts a
        JOIN patients p ON a.patient_id = p.id
        WHERE a.caretaker_id = ?
        ORDER BY a.timestamp DESC LIMIT 10
    ''', (session['user_id'],)).fetchall()
    
    conn.close()
    
    return render_template('geo_caretaker_dashboard.html', 
                         patients=patients,
                         alerts=alerts)

@app.route('/api/update_location', methods=['POST'])
def update_location():
    if 'user_id' not in session or session['role'] != 'patient':
        return jsonify({'error': 'Access denied'}), 403
    
    try:
        data = request.get_json()
        latitude = float(data['latitude'])
        longitude = float(data['longitude'])
        
        result = check_location_and_alert(session['user_id'], latitude, longitude)
        
        return jsonify({
            'status': 'success',
            'is_outside_zone': result['is_outside_zone'],
            'distance': result['distance_from_safe_zone'],
            'safe_radius': result['safe_zone_radius']
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/set_safe_zone', methods=['POST'])
def set_safe_zone():
    if 'user_id' not in session or session['role'] != 'patient':
        return jsonify({'error': 'Access denied'}), 403
    
    try:
        data = request.get_json()
        latitude = float(data['latitude'])
        longitude = float(data['longitude'])
        radius = int(data.get('radius', 500))
        
        conn = get_db_connection()
        conn.execute(
            'UPDATE patients SET safe_zone_lat = ?, safe_zone_lng = ?, safe_zone_radius = ? WHERE id = ?',
            (latitude, longitude, radius, session['user_id'])
        )
        conn.commit()
        conn.close()
        
        return jsonify({'status': 'success'})
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/emergency_alert', methods=['POST'])
def emergency_alert():
    if 'user_id' not in session or session['role'] != 'patient':
        return jsonify({'error': 'Access denied'}), 403
    
    try:
        conn = get_db_connection()
        patient = conn.execute(
            'SELECT * FROM patients WHERE id = ?', (session['user_id'],)
        ).fetchone()
        
        # Get caretakers
        caretakers = conn.execute('''
            SELECT c.* FROM caretakers c
            JOIN patient_caretaker pc ON c.id = pc.caretaker_id
            WHERE pc.patient_id = ?
        ''', (session['user_id'],)).fetchall()
        
        # Send emergency alerts
        for caretaker in caretakers:
            alert_message = f"EMERGENCY: Patient {patient['name']} activated emergency alert!"
            
            create_alert(session['user_id'], caretaker['id'], 'emergency', alert_message)
            
            if caretaker['email']:
                send_email_alert(caretaker['email'], patient['name'], "EMERGENCY ACTIVATED", 0)
            
            if caretaker['phone']:
                send_sms_alert(caretaker['phone'], patient['name'], "EMERGENCY ACTIVATED", 0)
        
        conn.close()
        
        return jsonify({'status': 'Emergency alerts sent to all caretakers'})
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/admin/link_patient_caretaker', methods=['GET', 'POST'])
def link_patient_caretaker():
    """Admin function to link patients with caretakers"""
    if request.method == 'POST':
        patient_id = request.form['patient_id']
        caretaker_id = request.form['caretaker_id']
        
        conn = get_db_connection()
        
        # Check if link already exists
        existing = conn.execute(
            'SELECT id FROM patient_caretaker WHERE patient_id = ? AND caretaker_id = ?',
            (patient_id, caretaker_id)
        ).fetchone()
        
        if not existing:
            conn.execute(
                'INSERT INTO patient_caretaker (patient_id, caretaker_id) VALUES (?, ?)',
                (patient_id, caretaker_id)
            )
            conn.commit()
            flash('Patient and caretaker linked successfully!')
        else:
            flash('Link already exists!')
        
        conn.close()
        return redirect(url_for('link_patient_caretaker'))
    
    # GET request - show form with available patients and caretakers
    conn = get_db_connection()
    patients = conn.execute('SELECT * FROM patients').fetchall()
    caretakers = conn.execute('SELECT * FROM caretakers').fetchall()
    existing_links = conn.execute('''
        SELECT p.name as patient_name, c.name as caretaker_name 
        FROM patient_caretaker pc
        JOIN patients p ON pc.patient_id = p.id
        JOIN caretakers c ON pc.caretaker_id = c.id
    ''').fetchall()
    conn.close()
    
    return render_template('geo_admin_link.html',
                         patients=patients,
                         caretakers=caretakers,
                         existing_links=existing_links)

# Initialize database
init_db()

if __name__ == '__main__':
    print("🌍 GeoGuard Tracking System Started!")
    print("📍 Safe Zone Coordinates:", Config.SAFE_ZONE_LAT, Config.SAFE_ZONE_LNG)
    print("📧 Email Alerts:", "Enabled" if Config.EMAIL_USERNAME else "Disabled")
    print("📱 SMS Alerts:", "Enabled" if Config.TWILIO_ACCOUNT_SID else "Disabled")
    app.run(debug=True, port=5001)