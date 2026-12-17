from django import forms
from django.contrib.auth.forms import UserCreationForm, AuthenticationForm
from django.contrib.auth.models import User
from .models import Poll, Question


class RegisterForm(UserCreationForm):
    username = forms.CharField(
        max_length=150,
        label='Имя пользователя (логин)',
        widget=forms.TextInput(attrs={'class': 'form-control', 'autocomplete': 'off'}),
        error_messages={
            'required': 'Введите имя пользователя.',
            'max_length': 'Слишком длинное имя (максимум 150 символов).',
        },
    )

    class Meta:
        model = User
        fields = ('username',)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].help_text = 'Обязательное поле. Максимум 150 символов. Можно использовать буквы, цифры, пробелы и @/./+/-/_.'
        self.fields['password1'].label = 'Пароль'
        self.fields['password1'].help_text = 'Пароль не должен быть слишком простым.'
        self.fields['password2'].label = 'Подтверждение пароля'
        self.fields['password2'].help_text = 'Введите тот же пароль ещё раз.'

        for field in self.fields.values():
            field.widget.attrs['class'] = 'form-control'
            field.widget.attrs['autocomplete'] = 'off'

    def clean_username(self):
        username = (self.cleaned_data.get('username') or '').strip()
        if not username:
            raise forms.ValidationError('Введите имя пользователя.')
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('Пользователь с таким именем уже существует. Выберите другое имя.')
        return username


class CustomAuthenticationForm(AuthenticationForm):
    def clean(self):
        username = self.cleaned_data.get('username')
        password = self.cleaned_data.get('password')
        if username and password:
            user = User.objects.filter(username=username).first()
            if not user:
                raise forms.ValidationError("Пользователя с таким именем не существует. Пожалуйста, зарегистрируйтесь.")
            if not user.check_password(password):
                raise forms.ValidationError("Неверный пароль. Попробуйте снова.")
        return super().clean()


class PollForm(forms.ModelForm):
    class Meta:
        model = Poll
        fields = ['title', 'description', 'form_type', 'duration_minutes', 'require_auth']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Например: Тест по основам Python'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Краткое описание для участников'}),
            'form_type': forms.Select(attrs={'class': 'form-select', 'id': 'id_form_type'}),
            'duration_minutes': forms.NumberInput(attrs={'class': 'form-control', 'min': 0, 'placeholder': 'Например, 5 (0 или пусто — без таймера)'}),
            'require_auth': forms.CheckboxInput(attrs={'class': 'form-check-input', 'id': 'id_require_auth'}),
        }

    def clean_duration_minutes(self):
        val = self.cleaned_data.get('duration_minutes')
        return val or None


class QuestionForm(forms.ModelForm):
    class Meta:
        model = Question
        fields = ['text', 'qtype', 'points', 'required', 'text_mode', 'correct_text']
        widgets = {
            'text': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Текст вопроса'}),
            'qtype': forms.Select(attrs={'class': 'form-select', 'id': 'id_qtype'}),
            'points': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'value': 1}),
            'required': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'text_mode': forms.Select(attrs={'class': 'form-select', 'id': 'id_text_mode'}),
            'correct_text': forms.TextInput(attrs={'class': 'form-control', 'id': 'id_correct_text', 'placeholder': 'Например: Москва'}),
        }