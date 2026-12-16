import os, time, base64
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
from sqlalchemy import inspect, text
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "change-this-secret-before-deploy")
app.config["REMEMBER_COOKIE_DURATION"] = timedelta(days=30)
app.config["REMEMBER_COOKIE_HTTPONLY"] = True
app.config["REMEMBER_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = True
app.config["MAX_CONTENT_LENGTH"] = 10 * 1024 * 1024
app.config["SQLALCHEMY_DATABASE_URI"] = os.getenv("DATABASE_URL", "sqlite:///exam_prep.db").replace("postgres://", "postgresql://")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    display_name = db.Column(db.String(100), default="")
    avatar_data = db.Column(db.Text, nullable=True)
    theme = db.Column(db.String(10), nullable=False, default="dark")
    grade = db.Column(db.String(2), default="9")
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    total_seconds = db.Column(db.Integer, default=0)

class Task(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    grade = db.Column(db.String(2), nullable=False)
    subject = db.Column(db.String(80), nullable=False)
    topic = db.Column(db.String(120), nullable=False)
    question = db.Column(db.Text, nullable=False)
    answer = db.Column(db.String(300), nullable=False)
    explanation = db.Column(db.Text, nullable=False)

class Attempt(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)
    task_id = db.Column(db.Integer, db.ForeignKey("task.id"), nullable=False)
    submitted = db.Column(db.String(300))
    correct = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@app.before_request
def start_visit():
    if current_user.is_authenticated:
        now = int(time.time())
        previous = request.cookies.get("visit_started")
        request.visit_started = int(previous) if previous and previous.isdigit() else now
    else:
        request.visit_started = None

@app.after_request
def track_visit(response):
    if current_user.is_authenticated and getattr(request, "visit_started", None):
        elapsed = max(0, min(int(time.time()) - request.visit_started, 300))
        if elapsed:
            current_user.total_seconds = (current_user.total_seconds or 0) + elapsed
            db.session.commit()
        response.set_cookie("visit_started", str(int(time.time())), httponly=True, samesite="Lax")
    return response

@app.route("/")
def index():
    return render_template("index.html", task_count=Task.query.count())

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username, email = request.form["username"].strip(), request.form["email"].strip().lower()
        if User.query.filter((User.username == username) | (User.email == email)).first():
            flash("Такой логин или email уже зарегистрирован.", "error")
        else:
            user = User(username=username, email=email, password_hash=generate_password_hash(request.form["password"]), display_name=username)
            db.session.add(user); db.session.commit(); login_user(user, remember=True)
            return redirect(url_for("dashboard"))
    return render_template("auth.html", mode="register")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        user = User.query.filter_by(email=request.form["email"].strip().lower()).first()
        if user and check_password_hash(user.password_hash, request.form["password"]):
            login_user(user, remember=True); return redirect(url_for("dashboard"))
        flash("Неверный email или пароль.", "error")
    return render_template("auth.html", mode="login")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))

@app.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        nickname = request.form.get("display_name", "").strip()
        if len(nickname) < 2:
            flash("Никнейм должен содержать минимум 2 символа.", "error")
            return redirect(url_for("profile"))
        current_user.display_name = nickname[:30]
        current_user.grade = request.form.get("grade", "9")
        current_user.theme = "dark" if request.form.get("theme") == "dark" else "light"
        avatar = request.files.get("avatar")
        if avatar and avatar.filename:
            image = avatar.read(2 * 1024 * 1024 + 1)
            valid_images = {
                "image/jpeg": image.startswith(bytes([255, 216, 255])),
                "image/png": image.startswith(bytes([137, 80, 78, 71, 13, 10, 26, 10])),
                "image/webp": image.startswith(b"RIFF") and image[8:12] == b"WEBP",
            }
            if len(image) > 2 * 1024 * 1024:
                flash("Аватар должен быть не больше 2 МБ.", "error")
                return redirect(url_for("profile"))
            if not valid_images.get(avatar.mimetype, False):
                flash("Подойдут только изображения JPG, PNG или WEBP.", "error")
                return redirect(url_for("profile"))
            current_user.avatar_data = "data:" + avatar.mimetype + ";base64," + base64.b64encode(image).decode("ascii")
        if request.form.get("remove_avatar") == "1":
            current_user.avatar_data = None
        db.session.commit()
        flash("Профиль обновлён.", "success")
        return redirect(url_for("profile"))
    return render_template("profile.html")

@app.route("/cats")
@login_required
def cats():
    return render_template("cats.html")

@app.route("/dashboard")
@login_required
def dashboard():
    attempts = Attempt.query.filter_by(user_id=current_user.id).order_by(Attempt.created_at.desc()).limit(8).all()
    total = Attempt.query.filter_by(user_id=current_user.id).count()
    correct = Attempt.query.filter_by(user_id=current_user.id, correct=True).count()
    return render_template("dashboard.html", attempts=attempts, total=total, correct=correct)

@app.route("/tasks")
@login_required
def tasks():
    grade = request.args.get("grade", current_user.grade)
    subject = request.args.get("subject", "")
    query = Task.query.filter_by(grade=grade)
    if subject: query = query.filter_by(subject=subject)
    items = query.order_by(Task.subject, Task.id).all()
    subjects = [r[0] for r in db.session.query(Task.subject).filter_by(grade=grade).distinct().all()]
    return render_template("tasks.html", tasks=items, subjects=subjects, grade=grade, selected_subject=subject)

@app.route("/task/<int:task_id>", methods=["GET", "POST"])
@login_required
def task_detail(task_id):
    task = db.get_or_404(Task, task_id)
    result = None
    if request.method == "POST":
        answer = request.form.get("answer", "").strip()
        correct = answer.casefold() == task.answer.strip().casefold()
        db.session.add(Attempt(user_id=current_user.id, task_id=task.id, submitted=answer, correct=correct))
        db.session.commit()
        result = {"correct": correct, "explanation": task.explanation, "answer": task.answer}
    return render_template("task.html", task=task, result=result)

@app.route("/api/tutor", methods=["POST"])
@login_required
def tutor():
    question = (request.form.get("question") or "").strip()
    image_file = request.files.get("image")
    if image_file and image_file.filename:
        return jsonify(error="Пока репетитор принимает задания только текстом. Вставьте условие задания в поле сообщения."), 400
    if not question:
        return jsonify(error="Напишите задание или вопрос текстом."), 400

    api_key = os.getenv("GROQ_API_KEY")
    if not api_key:
        return jsonify(answer="ИИ-репетитор пока не подключён. Добавьте GROQ_API_KEY в переменные окружения Render."), 200

    try:
        from openai import OpenAI
        client = OpenAI(
            api_key=api_key,
            base_url="https://api.groq.com/openai/v1"
        )
        response = client.chat.completions.create(
            model=os.getenv("GROQ_MODEL", "openai/gpt-oss-120b"),
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Ты доброжелательный репетитор для учеников 9 и 11 классов РФ. "
                        "Объясняй по-русски, простым и понятным языком, пошагово. "
                        "Помогай разобраться в теме, задавай наводящие вопросы и не просто выдавай ответ. "
                        "Если вопрос об экзамене, учитывай формат ОГЭ и ЕГЭ. "
                        "Проверяй вычисления и поясняй формулы. " 
                        "Математические выражения оформляй в LaTeX: короткие формулы в $...$, отдельные формулы в $...$. " 
                        "Не выводи служебные команды LaTeX без математического содержимого."
                    )
                },
                {"role": "user", "content": question}
            ],
            temperature=0.4,
            max_tokens=1200
        )
        answer = response.choices[0].message.content or "Не получилось подготовить ответ. Попробуйте переформулировать вопрос."
        return jsonify(answer=answer)
    except Exception:
        app.logger.exception("Groq tutor API error")
        return jsonify(answer="Не удалось связаться с бесплатным ИИ-сервисом. Проверьте GROQ_API_KEY и лимиты Groq."), 200

@app.errorhandler(413)
def too_large(_error):
    return jsonify(error="Файл слишком большой. Максимальный размер запроса — 10 МБ."), 413

def seed():
    if Task.query.count(): return
    samples = [
        ("9","Математика","Проценты","В магазине товар стоил 800 рублей. Его цену снизили на 15%. Сколько он стоит теперь?","680","15% от 800 равны 120. Вычитаем скидку: 800 − 120 = 680 рублей."),
        ("9","Русский язык","Орфография","В каком слове пишется одна буква Н: стекля..ый, деревя..ый, гости..ая?","гостиная","Слова «стеклянный» и «деревянный» — исключения с НН. В слове «гостиная» пишется одна Н."),
        ("11","Математика","Производная","Найдите значение производной функции f(x)=x²+3x в точке x=2.","7","f'(x)=2x+3. При x=2 получаем 2·2+3=7."),
        ("11","Физика","Механика","Тело движется равномерно со скоростью 5 м/с в течение 12 с. Какой путь оно прошло?","60","При равномерном движении s=vt=5·12=60 м.")
    ]
    for row in samples:
        db.session.add(Task(grade=row[0], subject=row[1], topic=row[2], question=row[3], answer=row[4], explanation=row[5]))
    db.session.commit()

with app.app_context():
    db.create_all()
    # Add the avatar column to existing databases without deleting user records.
    user_columns = {column["name"] for column in inspect(db.engine).get_columns("user")}
    if "avatar_data" not in user_columns:
        db.session.execute(text('ALTER TABLE "user" ADD COLUMN avatar_data TEXT'))
        db.session.commit()
    if "theme" not in user_columns:
        db.session.execute(text('ALTER TABLE "user" ADD COLUMN theme VARCHAR(10) NOT NULL DEFAULT \'dark\''))
        db.session.commit()
    seed()

if __name__ == "__main__":
    app.run(debug=True)
