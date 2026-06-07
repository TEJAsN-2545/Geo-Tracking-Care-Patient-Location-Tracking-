from flask import Flask, render_template, request, jsonify, redirect, url_for, flash, session
import sqlite3
import math
from datetime import datetime
import os

app = Flask(__name__)
app.secret_key = 'simple-geo-tracker-123'

# Initialize database
def init_db():
    conn = sqlite3.connect('simple_geo.db')
    c = conn.cursor()
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password TEXT NOT NULL,
            role TEXT NOT NULL,
            name TEXT NOT NULL,
            phone TEXT,
            email TEXT,
            safe_zone_lat REAL DEFAULT 28.6139,
            safe_zone_lng REAL DEFAULT 77.2090,
            safe_zone_radius INTEGER DEFAULT 500
        )
    ''')
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS location_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            latitude REAL NOT NULL,
            longitude REAL NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            is_outside_zone BOOLEAN DEFAULT FALSE
        )
    ''')
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS alerts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            message TEXT NOT NULL,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    conn.commit()
    conn.close()

def get_db_connection():
    conn = sqlite3.connect('simple_geo.db')
    conn.row_factory = sqlite3.Row
    return conn

def calculate_distance(lat1, lon1, lat2, lon2):
    R = 6371000
    lat1_rad = math.radians(lat1)
    lat2_rad = math.radians(lat2)
    delta_lat = math.radians(lat2 - lat1)
    delta_lon = math.radians(lon2 - lon1)
    
    a = (math.sin(delta_lat / 2) * math.sin(delta_lat / 2) +
         math.cos(lat1_rad) * math.cos(lat2_rad) *
         math.sin(delta_lon / 2) * math.sin(delta_lon / 2))
    
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c

# Routes
@app.route('/')
def index():
    if 'user_id' in session:
        if session['role'] == 'patient':
            return redirect(url_for('patient_dashboard'))
        else:
            return redirect(url_for('caretaker_dashboard'))
    return render_template('simple_index.html')

@app.route('/home')
def home():
    return redirect(url_for('index'))

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        name = request.form['name']
        
        conn = get_db_connection()
        
        existing_user = conn.execute(
            'SELECT id FROM users WHERE username = ?', (username,)
        ).fetchone()
        
        if existing_user:
            flash('Username already exists!')
            return redirect(url_for('register'))
        
        conn.execute(
            'INSERT INTO users (username, password, role, name) VALUES (?, ?, ?, ?)',
            (username, password, role, name)
        )
        conn.commit()
        conn.close()
        
        flash('Registration successful! Please login.')
        return redirect(url_for('login'))
    
    return render_template('simple_register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        conn = get_db_connection()
        user = conn.execute(
            'SELECT * FROM users WHERE username = ? AND password = ?', (username, password)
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
    
    return render_template('simple_login.html')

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
    user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    locations = conn.execute(
        'SELECT * FROM location_history WHERE user_id = ? ORDER BY timestamp DESC LIMIT 5',
        (session['user_id'],)
    ).fetchall()
    conn.close()
    
    return render_template('simple_patient_dashboard.html', user=user, locations=locations)

@app.route('/caretaker/dashboard')
def caretaker_dashboard():
    if 'user_id' not in session or session['role'] != 'caretaker':
        flash('Access denied.')
        return redirect(url_for('login'))
    
    conn = get_db_connection()
    patients = conn.execute('SELECT * FROM users WHERE role = "patient"').fetchall()
    
    # Get latest locations for all patients
    patient_data = []
    for patient in patients:
        latest_location = conn.execute(
            'SELECT * FROM location_history WHERE user_id = ? ORDER BY timestamp DESC LIMIT 1',
            (patient['id'],)
        ).fetchone()
        patient_data.append({'patient': patient, 'location': latest_location})
    
    alerts = conn.execute('SELECT * FROM alerts ORDER BY timestamp DESC LIMIT 10').fetchall()
    conn.close()
    
    return render_template('simple_caretaker_dashboard.html', 
                         patient_data=patient_data, 
                         alerts=alerts)

@app.route('/api/update_location', methods=['POST'])
def update_location():
    if 'user_id' not in session or session['role'] != 'patient':
        return jsonify({'error': 'Access denied'}), 403
    
    try:
        data = request.get_json()
        lat = float(data['latitude'])
        lng = float(data['longitude'])
        
        conn = get_db_connection()
        user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
        
        # Check if outside safe zone
        safe_lat = user['safe_zone_lat'] or 28.6139
        safe_lng = user['safe_zone_lng'] or 77.2090
        safe_radius = user['safe_zone_radius'] or 500
        
        distance = calculate_distance(lat, lng, safe_lat, safe_lng)
        is_outside = distance > safe_radius
        
        # Save location
        conn.execute(
            'INSERT INTO location_history (user_id, latitude, longitude, is_outside_zone) VALUES (?, ?, ?, ?)',
            (session['user_id'], lat, lng, is_outside)
        )
        
        # Create alert if outside zone
        if is_outside:
            conn.execute(
                'INSERT INTO alerts (user_id, message) VALUES (?, ?)',
                (session['user_id'], f'Patient {user["name"]} is {distance:.0f}m outside safe zone!')
            )
        
        conn.commit()
        conn.close()
        
        return jsonify({
            'status': 'success',
            'is_outside_zone': is_outside,
            'distance': distance,
            'safe_radius': safe_radius
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/set_safe_zone', methods=['POST'])
def set_safe_zone():
    if 'user_id' not in session or session['role'] != 'patient':
        return jsonify({'error': 'Access denied'}), 403
    
    try:
        data = request.get_json()
        lat = float(data['latitude'])
        lng = float(data['longitude'])
        radius = int(data.get('radius', 500))
        
        conn = get_db_connection()
        conn.execute(
            'UPDATE users SET safe_zone_lat = ?, safe_zone_lng = ?, safe_zone_radius = ? WHERE id = ?',
            (lat, lng, radius, session['user_id'])
        )
        conn.commit()
        conn.close()
        
        return jsonify({'status': 'success'})
    except Exception as e:
        return jsonify({'error': str(e)}), 400

@app.route('/api/emergency', methods=['POST'])
def emergency_alert():
    if 'user_id' not in session or session['role'] != 'patient':
        return jsonify({'error': 'Access denied'}), 403
    
    conn = get_db_connection()
    user = conn.execute('SELECT * FROM users WHERE id = ?', (session['user_id'],)).fetchone()
    
    conn.execute(
        'INSERT INTO alerts (user_id, message) VALUES (?, ?)',
        (session['user_id'], f'🚨 EMERGENCY: Patient {user["name"]} needs immediate help!')
    )
    conn.commit()
    conn.close()
    
    return jsonify({'status': 'Emergency alert sent!'})

# Initialize
init_db()

if __name__ == '__main__':
    print("📍 Simple GeoGuard Started!")
    print("🌐 Open: http://localhost:5002")
    app.run(debug=True, port=5002)