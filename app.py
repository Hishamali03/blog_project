import os
import uuid
from flask import Flask, render_template, request, redirect, url_for, session, flash 
from werkzeug.utils import secure_filename
from datetime import datetime
from models import db, Post, User

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///blog.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-secret-change-me')

# Image upload config
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

db.init_app(app)

# Create database tables
with app.app_context():
    db.create_all()
    # Ensure 'author' column exists (SQLite only; best-effort)
    try:
        from sqlalchemy import inspect, text
        inspector = inspect(db.engine)
        cols = [c['name'] for c in inspector.get_columns('post')]
        if 'author' not in cols:
            db.session.execute(text('ALTER TABLE post ADD COLUMN author VARCHAR(80)'))
            db.session.commit()
    except Exception:
        pass

@app.context_processor
def inject_current_user():
    user = None
    if session.get('user_id'):
        user = User.query.get(session['user_id'])
    def avatar_url(u):
        if not u or not getattr(u, 'avatar_filename', None):
            return None
        return url_for('static', filename=f"uploads/{u.avatar_filename}")
    return dict(current_user_obj=user, avatar_url=avatar_url)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def generate_unique_filename(original_name: str) -> str:
    base = secure_filename(original_name) or 'upload'
    name, ext = os.path.splitext(base)
    return f"{name}-{uuid.uuid4().hex[:8]}{ext}"

def current_username():
    return session.get('username')

def require_login():
    if not current_username():
        flash('Please log in to continue.', 'warning')
        return redirect(url_for('login'))
    return None

@app.route('/')
def index():
    posts = Post.query.order_by(Post.published_date.desc()).all()
    # Build a simple author -> user map for avatars (small scale convenience)
    authors = {p.author for p in posts if p.author}
    users = {u.username: u for u in User.query.filter(User.username.in_(authors)).all()} if authors else {}
    return render_template('index.html', posts=posts, authors_map=users)

@app.route('/create', methods=['GET', 'POST'])
def create():
    if request.method == 'POST':
        gate = require_login()
        if gate:
            return gate
    if request.method == 'POST':
        title = request.form['title']
        content = request.form['content']
        image = request.files.get('image')
        filename = None

        if image and allowed_file(image.filename):
            filename = generate_unique_filename(image.filename)
            image.save(os.path.join(app.config['UPLOAD_FOLDER'], filename))

        new_post = Post(
            title=title,
            content=content,
            image_filename=filename,
            published_date=datetime.utcnow(),
            author=current_username()
        )

        db.session.add(new_post)
        db.session.commit()
        return redirect(url_for('index'))

    return render_template('create.html')
@app.route('/edit/<int:post_id>', methods=['GET', 'POST'])
def edit(post_id):
    post = Post.query.get_or_404(post_id)
    if request.method == 'POST':
        gate = require_login()
        if gate:
            return gate
        if post.author and post.author != current_username():
            flash('You are not allowed to edit this post.', 'danger')
            return redirect(url_for('view_post', post_id=post.id))
    if request.method == 'POST':
        post.title = request.form['title']
        post.content = request.form['content']

        if 'image' in request.files:
            image = request.files['image']
            if image and image.filename != '' and allowed_file(image.filename):
                filename = generate_unique_filename(image.filename)
                image_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                image.save(image_path)
                post.image_filename = filename

        db.session.commit()
        return redirect(url_for('view_post', post_id=post.id))
    return render_template('edit.html', post=post)


@app.route('/delete/<int:post_id>')
def delete(post_id):
    post = Post.query.get_or_404(post_id)
    gate = require_login()
    if gate:
        return gate
    if post.author and post.author != current_username():
        flash('You are not allowed to delete this post.', 'danger')
        return redirect(url_for('view_post', post_id=post.id))
    db.session.delete(post)
    db.session.commit()
    flash('Post deleted.', 'success')
    return redirect(url_for('index'))

@app.route('/post/<int:post_id>')
def view_post(post_id):
    post = Post.query.get_or_404(post_id)
    author_user = User.query.filter_by(username=post.author).first() if post.author else None
    return render_template('view_post.html', post=post, current_user=current_username(), author_user=author_user)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        confirm = request.form.get('confirm') or ''
        if not username or not password:
            flash('Username and password are required.', 'warning')
            return redirect(url_for('register'))
        if password != confirm:
            flash('Passwords do not match.', 'warning')
            return redirect(url_for('register'))
        from werkzeug.security import generate_password_hash
        if User.query.filter_by(username=username).first():
            flash('Username already taken.', 'warning')
            return redirect(url_for('register'))
        # Optional avatar upload
        avatar = request.files.get('avatar')
        avatar_filename = None
        if avatar and avatar.filename and allowed_file(avatar.filename):
            avatar_filename = generate_unique_filename(avatar.filename)
            avatar.save(os.path.join(app.config['UPLOAD_FOLDER'], avatar_filename))
        user = User(username=username, password_hash=generate_password_hash(password), avatar_filename=avatar_filename)
        db.session.add(user)
        db.session.commit()
        flash('Registration successful. Please log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = (request.form.get('username') or '').strip()
        password = request.form.get('password') or ''
        if not username or not password:
            flash('Username and password are required.', 'warning')
            return redirect(url_for('login'))
        user = User.query.filter_by(username=username).first()
        from werkzeug.security import check_password_hash
        if not user or not check_password_hash(user.password_hash, password):
            flash('Invalid credentials.', 'danger')
            return redirect(url_for('login'))
        session['username'] = user.username
        session['user_id'] = user.id
        flash(f'Welcome, {user.username}!', 'success')
        return redirect(url_for('index'))
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('username', None)
    flash('You have been logged out.', 'info')
    return redirect(url_for('index'))

if __name__ == '__main__':
    app.run(debug=True)
