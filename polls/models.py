from django.db import models
from django.conf import settings
from django.utils.text import slugify
import uuid


class Poll(models.Model):
    STATUS_DRAFT = 'draft'
    STATUS_PUBLISHED = 'published'
    STATUS_CLOSED = 'closed'
    STATUS_CHOICES = [
        (STATUS_DRAFT, 'Черновик'),
        (STATUS_PUBLISHED, 'Опубликован'),
        (STATUS_CLOSED, 'Закрыт'),
    ]

    FORM_TEST = 'test'
    FORM_SURVEY = 'survey'
    FORM_CHOICES = [
        (FORM_TEST, 'Тест'),
        (FORM_SURVEY, 'Опрос'),
    ]

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='polls')
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    form_type = models.CharField(max_length=10, choices=FORM_CHOICES, default=FORM_TEST)
    duration_minutes = models.PositiveIntegerField(
        null=True, blank=True,
        help_text='Для теста: длительность в минутах. Пусто или 0 — без таймера.'
    )
    require_auth = models.BooleanField(
        default=False,
        help_text='Только для зарегистрированных пользователей'
    )
    slug = models.SlugField(max_length=220, unique=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title) or 'poll'
            self.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        super().save(*args, **kwargs)

    def __str__(self):
        return self.title


class Question(models.Model):
    TYPE_SINGLE = 'single'
    TYPE_ORDER = 'order'
    TYPE_PAIR = 'pair'
    # Расширения (оставлены для совместимости)
    TYPE_MULTIPLE = 'multiple'
    TYPE_TEXT = 'text'

    TYPE_CHOICES = [
        (TYPE_SINGLE, 'Один вариант'),
        (TYPE_ORDER, 'Порядок действий'),
        (TYPE_PAIR, 'Сопоставление пар'),
        (TYPE_MULTIPLE, 'Несколько вариантов'),
        (TYPE_TEXT, 'Текстовый ответ'),
    ]

    TEXT_MODE_NONE = 'none'
    TEXT_MODE_SHORT = 'short'
    TEXT_MODE_MANUAL = 'manual'
    TEXT_MODE_CHOICES = [
        (TEXT_MODE_NONE, 'Без оценки (просто опрос)'),
        (TEXT_MODE_SHORT, 'Короткий ответ (авто-проверка)'),
        (TEXT_MODE_MANUAL, 'Развернутый ответ (проверю сам)'),
    ]

    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='questions')
    text = models.CharField(max_length=300)
    qtype = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_SINGLE)
    points = models.PositiveIntegerField(default=1, help_text='Максимальный балл за вопрос')
    required = models.BooleanField(default=False)
    order = models.PositiveIntegerField(default=0)

    # Для текстовых вопросов (совместимость/расширения)
    text_mode = models.CharField(max_length=20, choices=TEXT_MODE_CHOICES, default=TEXT_MODE_NONE, blank=True)
    correct_text = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.text


class Option(models.Model):
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='options')
    text = models.CharField(max_length=200)
    order = models.PositiveIntegerField(default=0)  # Для 'order' — правильная позиция 0,1,2...
    is_correct = models.BooleanField(default=False)  # Для 'single' / 'multiple'
    pair_match = models.CharField(
        max_length=200, blank=True, default='',
        help_text='Правая часть пары (для типа "Сопоставление пар")'
    )

    class Meta:
        ordering = ['order', 'id']

    def __str__(self):
        return self.text


class Response(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='responses')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        null=True, blank=True
    )
    score = models.FloatField(default=0)
    max_score = models.FloatField(default=0)
    started_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        who = self.user.username if self.user else 'Гость'
        return f"{who} — {self.poll.title} ({self.score}/{self.max_score})"


class Answer(models.Model):
    response = models.ForeignKey(Response, on_delete=models.CASCADE, related_name='answers')
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    options = models.ManyToManyField(Option, blank=True)
    text = models.TextField(blank=True)
    is_correct = models.BooleanField(null=True, blank=True)
    payload = models.JSONField(
        null=True, blank=True,
        help_text='JSON для хранения порядка (order) или выбранных пар (pair)'
    )

    def __str__(self):
        return f"Ответ на «{self.question.text}»"
    