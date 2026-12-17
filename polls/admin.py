from django.contrib import admin
from .models import Poll, Question, Option, Response, Answer

admin.site.register([Poll, Question, Option, Response, Answer])