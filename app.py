from flask import Flask, render_template, request, redirect, url_for, session, flash
from flask_mysqldb import MySQL
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from datetime import date
import random
from decimal import Decimal

app = Flask(__name__)
app.config.from_object('config.Config')

mysql = MySQL(app)

# ─── Decorators ───────────────────────────────────────────────

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in first.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

def admin_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if session.get('role') not in ['admin', 'manager', 'teller']:
            flash('Access denied.', 'danger')
            return redirect(url_for('customer_dashboard'))
        return f(*args, **kwargs)
    return decorated

# ─── Helper ───────────────────────────────────────────────────

def generate_account_number():
    return 'ACC' + str(random.randint(1000000000, 9999999999))

# ─── Auth Routes ──────────────────────────────────────────────

@app.route('/')
def index():
    return redirect(url_for('login'))

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email    = request.form['email']
        password = request.form['password']
        role     = request.form['role']

        cur = mysql.connection.cursor()

        if role == 'customer':
            cur.execute("SELECT * FROM customers WHERE email = %s AND is_active = TRUE", (email,))
            user = cur.fetchone()
            if user and check_password_hash(user['password_hash'], password):
                session['user_id']   = user['customer_id']
                session['user_name'] = user['full_name']
                session['role']      = 'customer'
                cur.close()
                return redirect(url_for('customer_dashboard'))
        else:
            cur.execute("SELECT * FROM employees WHERE email = %s AND is_active = TRUE", (email,))
            user = cur.fetchone()
            if user and check_password_hash(user['password_hash'], password):
                session['user_id']   = user['employee_id']
                session['user_name'] = user['full_name']
                session['role']      = user['role']
                cur.close()
                return redirect(url_for('admin_dashboard'))

        cur.close()
        flash('Invalid email or password.', 'danger')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        full_name  = request.form['full_name']
        email      = request.form['email']
        password   = generate_password_hash(request.form['password'])
        phone      = request.form['phone']
        address    = request.form['address']
        dob        = request.form['dob']
        nat_id     = request.form['national_id']

        cur = mysql.connection.cursor()
        try:
            cur.execute("""
                INSERT INTO customers
                    (full_name, email, password_hash, phone, address, date_of_birth, national_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (full_name, email, password, phone, address, dob, nat_id))
            mysql.connection.commit()

            cur.execute("SELECT customer_id FROM customers WHERE email = %s", (email,))
            cust = cur.fetchone()
            acc_no = generate_account_number()
            cur.execute("""
                INSERT INTO accounts
                    (customer_id, branch_id, account_number, account_type, balance, interest_rate, opened_date)
                VALUES (%s, 1, %s, 'savings', 0.00, 4.00, %s)
            """, (cust['customer_id'], acc_no, date.today()))
            mysql.connection.commit()
            cur.close()
            flash(f'Account created successfully! Your account number is {acc_no}. Please log in.', 'success')
            return redirect(url_for('login'))
        except Exception as e:
            mysql.connection.rollback()
            cur.close()
            flash('Email or National ID already exists.', 'danger')
    return render_template('register.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully.', 'info')
    return redirect(url_for('login'))

# ─── Customer Routes ──────────────────────────────────────────

@app.route('/customer/dashboard')
@login_required
def customer_dashboard():
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT a.*, b.branch_name FROM accounts a
        JOIN branches b ON a.branch_id = b.branch_id
        WHERE a.customer_id = %s AND a.is_active = TRUE
    """, (session['user_id'],))
    accounts = cur.fetchall()

    cur.execute("""
        SELECT t.*, a.account_number FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id
        WHERE a.customer_id = %s
        ORDER BY t.transaction_date DESC LIMIT 5
    """, (session['user_id'],))
    recent_txns = cur.fetchall()
    cur.close()
    return render_template('customer/dashboard.html', accounts=accounts, recent_txns=recent_txns)

@app.route('/customer/deposit', methods=['POST'])
@login_required
def deposit():
    account_id = request.form['account_id']
    amount = Decimal(request.form['amount'])
    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = %s AND customer_id = %s",
                (account_id, session['user_id']))
    acc = cur.fetchone()
    if acc and amount > Decimal('0'):
        new_balance = acc['balance'] + amount
        cur.execute("UPDATE accounts SET balance = %s WHERE account_id = %s",
                    (new_balance, account_id))
        cur.execute("""
            INSERT INTO transactions
                (account_id, transaction_type, amount, balance_after, description)
            VALUES (%s, 'deposit', %s, %s, 'Self deposit')
        """, (account_id, amount, new_balance))
        mysql.connection.commit()
        flash(f'₹{amount:,.2f} deposited successfully!', 'success')
    else:
        flash('Invalid deposit.', 'danger')
    cur.close()
    return redirect(url_for('customer_dashboard'))

@app.route('/customer/withdraw', methods=['POST'])
@login_required
def withdraw():
    account_id = request.form['account_id']
    amount = Decimal(request.form['amount'])
    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = %s AND customer_id = %s",
                (account_id, session['user_id']))
    acc = cur.fetchone()
    if acc and amount > 0 and acc['balance'] >= amount:
        new_balance = acc['balance'] - amount
        cur.execute("UPDATE accounts SET balance = %s WHERE account_id = %s",
                    (new_balance, account_id))
        cur.execute("""
            INSERT INTO transactions
                (account_id, transaction_type, amount, balance_after, description)
            VALUES (%s, 'withdrawal', %s, %s, 'Self withdrawal')
        """, (account_id, amount, new_balance))
        mysql.connection.commit()
        flash(f'₹{amount:,.2f} withdrawn successfully!', 'success')
    else:
        flash('Insufficient balance or invalid amount.', 'danger')
    cur.close()
    return redirect(url_for('customer_dashboard'))

@app.route('/customer/transfer', methods=['POST'])
@login_required
def transfer():
    from_account_id   = request.form['account_id']
    to_account_number = request.form['to_account_number']
    amount = Decimal(request.form['amount'])
    cur = mysql.connection.cursor()
    cur.execute("SELECT * FROM accounts WHERE account_id = %s AND customer_id = %s",
                (from_account_id, session['user_id']))
    from_acc = cur.fetchone()
    cur.execute("SELECT * FROM accounts WHERE account_number = %s AND is_active = TRUE",
                (to_account_number,))
    to_acc = cur.fetchone()
    if from_acc and to_acc and amount > 0 and from_acc['balance'] >= amount:
        new_from = from_acc['balance'] - amount
        new_to   = to_acc['balance']   + amount
        cur.execute("UPDATE accounts SET balance = %s WHERE account_id = %s",
                    (new_from, from_account_id))
        cur.execute("UPDATE accounts SET balance = %s WHERE account_id = %s",
                    (new_to, to_acc['account_id']))
        cur.execute("""INSERT INTO transactions
            (account_id, transaction_type, amount, balance_after, description)
            VALUES (%s,'transfer_out',%s,%s,%s)
        """, (from_account_id, amount, new_from, f'Transfer to {to_account_number}'))
        cur.execute("""INSERT INTO transactions
            (account_id, transaction_type, amount, balance_after, description)
            VALUES (%s,'transfer_in',%s,%s,%s)
        """, (to_acc['account_id'], amount, new_to, f'Transfer from {from_acc["account_number"]}'))
        mysql.connection.commit()
        flash(f'₹{amount:,.2f} transferred successfully!', 'success')
    else:
        flash('Transfer failed. Check account number or balance.', 'danger')
    cur.close()
    return redirect(url_for('customer_dashboard'))

@app.route('/customer/transactions')
@login_required
def customer_transactions():
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT t.*, a.account_number FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id
        WHERE a.customer_id = %s
        ORDER BY t.transaction_date DESC
    """, (session['user_id'],))
    txns = cur.fetchall()
    cur.close()
    return render_template('customer/transactions.html', transactions=txns)

@app.route('/customer/loans', methods=['GET', 'POST'])
@login_required
def customer_loans():
    cur = mysql.connection.cursor()
    if request.method == 'POST':
        loan_type = request.form['loan_type']
        amount    = float(request.form['amount'])
        tenure    = int(request.form['tenure'])
        rate      = {'personal': 12.0, 'home': 8.5, 'car': 9.5, 'education': 7.0}.get(loan_type, 10.0)
        emi       = round((amount * rate / 1200) / (1 - (1 + rate / 1200) ** (-tenure)), 2)
        cur.execute("""
            INSERT INTO loans
                (customer_id, branch_id, loan_type, principal_amount,
                 interest_rate, tenure_months, emi_amount)
            VALUES (%s, 1, %s, %s, %s, %s, %s)
        """, (session['user_id'], loan_type, amount, rate, tenure, emi))
        mysql.connection.commit()
        flash(f'Loan application submitted! EMI: ₹{emi:,.2f}/month', 'success')

    cur.execute("SELECT * FROM loans WHERE customer_id = %s ORDER BY applied_at DESC",
                (session['user_id'],))
    loans = cur.fetchall()
    cur.close()
    return render_template('customer/loans.html', loans=loans)

# ─── Admin Routes ─────────────────────────────────────────────

@app.route('/admin/dashboard')
@login_required
@admin_required
def admin_dashboard():
    cur = mysql.connection.cursor()
    cur.execute("SELECT COUNT(*) as count FROM customers WHERE is_active=TRUE")
    total_customers = cur.fetchone()['count']
    cur.execute("SELECT COUNT(*) as count FROM accounts WHERE is_active=TRUE")
    total_accounts = cur.fetchone()['count']
    cur.execute("SELECT SUM(balance) as total FROM accounts WHERE is_active=TRUE")
    total_deposits = cur.fetchone()['total'] or 0
    cur.execute("SELECT COUNT(*) as count FROM loans WHERE status='pending'")
    pending_loans = cur.fetchone()['count']
    cur.execute("""
        SELECT t.*, a.account_number, c.full_name
        FROM transactions t
        JOIN accounts a ON t.account_id = a.account_id
        JOIN customers c ON a.customer_id = c.customer_id
        ORDER BY t.transaction_date DESC LIMIT 10
    """)
    recent_txns = cur.fetchall()
    cur.close()
    return render_template('admin/dashboard.html',
        total_customers=total_customers,
        total_accounts=total_accounts,
        total_deposits=total_deposits,
        pending_loans=pending_loans,
        recent_txns=recent_txns)

@app.route('/admin/customers')
@login_required
@admin_required
def admin_customers():
    cur = mysql.connection.cursor()
    cur.execute("""
        SELECT c.*, COUNT(a.account_id) as account_count
        FROM customers c
        LEFT JOIN accounts a ON c.customer_id = a.customer_id
        GROUP BY c.customer_id
        ORDER BY c.created_at DESC
    """)
    customers = cur.fetchall()
    cur.close()
    return render_template('admin/customers.html', customers=customers)

@app.route('/admin/loans', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_loans():
    cur = mysql.connection.cursor()
    if request.method == 'POST':
        loan_id = request.form['loan_id']
        action  = request.form['action']
        status  = 'approved' if action == 'approve' else 'rejected'
        cur.execute("""
            UPDATE loans SET status=%s, approved_by=%s, disbursed_date=%s
            WHERE loan_id=%s
        """, (status, session['user_id'], date.today() if status == 'approved' else None, loan_id))
        mysql.connection.commit()
        flash(f'Loan {status} successfully.', 'success')

    cur.execute("""
        SELECT l.*, c.full_name, c.email FROM loans l
        JOIN customers c ON l.customer_id = c.customer_id
        ORDER BY l.applied_at DESC
    """)
    loans = cur.fetchall()
    cur.close()
    return render_template('admin/loans.html', loans=loans)

@app.route('/admin/create_customer', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_customer():
    if request.method == 'POST':
        full_name   = request.form['full_name']
        email       = request.form['email']
        password    = generate_password_hash(request.form['password'])
        phone       = request.form['phone']
        address     = request.form['address']
        dob         = request.form['dob']
        nat_id      = request.form['national_id']
        acc_type    = request.form['account_type']
        initial_bal = float(request.form['initial_balance'] or 0)

        cur = mysql.connection.cursor()
        try:
            cur.execute("""
                INSERT INTO customers
                    (full_name, email, password_hash, phone, address, date_of_birth, national_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
            """, (full_name, email, password, phone, address, dob, nat_id))
            mysql.connection.commit()

            cur.execute("SELECT customer_id FROM customers WHERE email = %s", (email,))
            cust = cur.fetchone()
            acc_no = generate_account_number()
            rate = {'savings': 4.00, 'current': 2.00, 'fixed_deposit': 7.00}.get(acc_type, 4.00)

            cur.execute("""
                INSERT INTO accounts
                    (customer_id, branch_id, account_number, account_type, balance, interest_rate, opened_date)
                VALUES (%s, 1, %s, %s, %s, %s, %s)
            """, (cust['customer_id'], acc_no, acc_type, initial_bal, rate, date.today()))
            mysql.connection.commit()

            if initial_bal > 0:
                cur.execute("SELECT account_id FROM accounts WHERE account_number = %s", (acc_no,))
                acc = cur.fetchone()
                cur.execute("""
                    INSERT INTO transactions
                        (account_id, transaction_type, amount, balance_after, description, performed_by)
                    VALUES (%s, 'deposit', %s, %s, 'Initial deposit by employee', %s)
                """, (acc['account_id'], initial_bal, initial_bal, session['user_id']))
                mysql.connection.commit()

            cur.close()
            flash(f'Customer {full_name} created! Account No: {acc_no}', 'success')
            return redirect(url_for('admin_customers'))
        except Exception as e:
            mysql.connection.rollback()
            cur.close()
            flash(f'Error: {str(e)}', 'danger')

    return render_template('admin/create_customer.html')


@app.route('/admin/create_account', methods=['GET', 'POST'])
@login_required
@admin_required
def admin_create_account():
    cur = mysql.connection.cursor()
    if request.method == 'POST':
        customer_id = request.form['customer_id']
        acc_type    = request.form['account_type']
        initial_bal = float(request.form['initial_balance'] or 0)
        rate = {'savings': 4.00, 'current': 2.00, 'fixed_deposit': 7.00}.get(acc_type, 4.00)
        acc_no = generate_account_number()

        try:
            cur.execute("""
                INSERT INTO accounts
                    (customer_id, branch_id, account_number, account_type, balance, interest_rate, opened_date)
                VALUES (%s, 1, %s, %s, %s, %s, %s)
            """, (customer_id, acc_no, acc_type, initial_bal, rate, date.today()))
            mysql.connection.commit()

            if initial_bal > 0:
                cur.execute("SELECT account_id FROM accounts WHERE account_number = %s", (acc_no,))
                acc = cur.fetchone()
                cur.execute("""
                    INSERT INTO transactions
                        (account_id, transaction_type, amount, balance_after, description, performed_by)
                    VALUES (%s, 'deposit', %s, %s, 'Initial deposit by employee', %s)
                """, (acc['account_id'], initial_bal, initial_bal, session['user_id']))
                mysql.connection.commit()

            cur.close()
            flash(f'Account {acc_no} created successfully!', 'success')
            return redirect(url_for('admin_customers'))
        except Exception as e:
            mysql.connection.rollback()
            cur.close()
            flash(f'Error: {str(e)}', 'danger')

    cur.execute("SELECT customer_id, full_name, email FROM customers WHERE is_active = TRUE ORDER BY full_name")
    customers = cur.fetchall()
    cur.close()
    return render_template('admin/create_account.html', customers=customers)


if __name__ == '__main__':
    app.run(debug=True)