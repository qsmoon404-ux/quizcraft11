import random
from datetime import timedelta
import uuid

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import Http404
from django.db import IntegrityError
from django.db.models import Count, Q
from django.utils import timezone
from django.utils.text import slugify
from django.views.decorators.http import require_POST

from .forms import RegisterForm, CustomAuthenticationForm, PollForm, QuestionForm
from .models import Poll, Question, Option, Response, Answer


def landing(request):
    if request.user.is_authenticated:
        return redirect('poll_catalog')
    return render(request, 'polls/landing.html')


def register(request):
    if request.user.is_authenticated:
        return redirect('poll_catalog')

    next_url = request.POST.get('next') or request.GET.get('next') or ''

    if request.method == 'POST':
        form = RegisterForm(request.POST)
        if form.is_valid():
            try:
                user = form.save()
                login(request, user)
                if next_url:
                    return redirect(next_url)
                return redirect('poll_catalog')
            except IntegrityError:
                messages.error(request, 'Пользователь с таким именем уже существует. Выберите другое имя.')
        else:
            messages.error(request, 'Проверьте правильность заполнения формы.')
    else:
        form = RegisterForm()

    return render(request, 'polls/register.html', {'form': form, 'next': next_url})


@login_required
def poll_catalog(request):
    polls = Poll.objects.filter(status=Poll.STATUS_PUBLISHED).exclude(owner=request.user).order_by('-created_at')
    taken_poll_ids = Response.objects.filter(
        user=request.user, submitted_at__isnull=False
    ).values_list('poll_id', flat=True)
    return render(request, 'polls/poll_catalog.html', {
        'polls': polls,
        'taken_poll_ids': taken_poll_ids
    })


@login_required
def poll_list(request):
    polls = Poll.objects.filter(owner=request.user).order_by('-created_at')
    active_count = polls.filter(status=Poll.STATUS_PUBLISHED).count()
    return render(request, 'polls/poll_list.html', {
        'polls': polls,
        'active_count': active_count,
    })


@login_required
def poll_create(request):
    if request.method == 'POST':
        form = PollForm(request.POST)
        if form.is_valid():
            poll = form.save(commit=False)
            poll.owner = request.user
            poll.save()
            messages.success(request, 'Форма создана. Добавьте вопросы.')
            return redirect('poll_edit', pk=poll.pk)
    else:
        form = PollForm()
    return render(request, 'polls/poll_form.html', {'form': form})


@login_required
def poll_copy(request, pk):
    if request.method != 'POST':
        return redirect('poll_list')
    original = get_object_or_404(Poll, pk=pk, owner=request.user)
    copy = Poll.objects.create(
        owner=request.user,
        title=f"{original.title} (копия)",
        description=original.description,
        form_type=original.form_type,
        duration_minutes=original.duration_minutes,
        require_auth=original.require_auth,
        status=Poll.STATUS_DRAFT,
    )
    for q in original.questions.all():
        nq = Question.objects.create(
            poll=copy,
            text=q.text,
            qtype=q.qtype,
            points=q.points,
            required=q.required,
            order=q.order,
            text_mode=q.text_mode,
            correct_text=q.correct_text,
        )
        for o in q.options.all():
            Option.objects.create(
                question=nq,
                text=o.text,
                order=o.order,
                is_correct=o.is_correct,
                pair_match=o.pair_match,
            )
    messages.success(request, 'Создана копия формы без ответов. Исходная форма и её результаты сохранены.')
    return redirect('poll_edit', pk=copy.pk)


@login_required
def poll_edit(request, pk):
    poll = get_object_or_404(Poll, pk=pk, owner=request.user)
    locked = poll.responses.filter(submitted_at__isnull=False).exists()
    poll_form = PollForm(instance=poll)
    question_form = QuestionForm()
    prev_options = []
    prev_qtype = 'single'

    if request.method == 'POST':
        if locked and ('save_poll' in request.POST or 'add_question' in request.POST):
            messages.error(request, 'Форма уже имеет ответы. Изменять настройки, вопросы, ключи, баллы и длительность нельзя — создайте копию.')
            return redirect('poll_edit', pk=poll.pk)

        if 'save_poll' in request.POST:
            poll_form = PollForm(request.POST, instance=poll)
            if poll_form.is_valid():
                poll_form.save()
                messages.success(request, 'Настройки формы сохранены.')
                return redirect('poll_edit', pk=poll.pk)
            else:
                messages.error(request, 'Не удалось сохранить настройки формы.')

        elif 'add_question' in request.POST:
            question_form = QuestionForm(request.POST)
            prev_qtype = request.POST.get('qtype', 'single')

            option_indices = []
            for key in request.POST.keys():
                if key.startswith('opt_text_'):
                    idx_part = key.replace('opt_text_', '')
                    if idx_part.isdigit():
                        option_indices.append(int(idx_part))

            options = []
            for idx in sorted(option_indices):
                order_raw = request.POST.get(f'opt_order_{idx}', '').strip()
                order_num = int(order_raw) if order_raw.isdigit() and int(order_raw) > 0 else idx + 1
                options.append({
                    'text': request.POST.get(f'opt_text_{idx}', '').strip(),
                    'is_correct': f'opt_correct_{idx}' in request.POST,
                    'pair_match': request.POST.get(f'opt_pair_{idx}', '').strip(),
                    'order_num': order_num,
                })
            prev_options = options

            if question_form.is_valid():
                qtype = question_form.cleaned_data['qtype']
                text_mode = question_form.cleaned_data.get('text_mode', Question.TEXT_MODE_NONE)
                correct_text = (question_form.cleaned_data.get('correct_text') or '').strip()
                error_msg = None

                if qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
                    clean = [(o['text'], o['is_correct']) for o in options if o['text']]
                    if len(clean) < 2:
                        error_msg = 'Для вопроса с вариантами нужно минимум два заполненных варианта ответа.'
                    elif poll.form_type == Poll.FORM_TEST and qtype == Question.TYPE_SINGLE:
                        cnt_correct = sum(1 for _, c in clean if c)
                        if cnt_correct == 0:
                            error_msg = 'Отметьте правильный вариант галочкой «Верный».'
                        elif cnt_correct > 1:
                            error_msg = 'Для вопроса с одним вариантом можно отметить только один правильный ответ.'
                    elif poll.form_type == Poll.FORM_TEST and qtype == Question.TYPE_MULTIPLE:
                        if sum(1 for _, c in clean if c) == 0:
                            error_msg = 'Отметьте хотя бы один правильный вариант галочкой «Верный».'

                elif qtype == Question.TYPE_ORDER:
                    clean = [o for o in options if o['text']]
                    if len(clean) < 2:
                        error_msg = 'Для вопроса «Порядок действий» нужно минимум два элемента.'

                elif qtype == Question.TYPE_PAIR:
                    clean_pairs = [(o['text'], o['pair_match']) for o in options if o['text'] and o['pair_match']]
                    if len(clean_pairs) < 2:
                        error_msg = 'Для вопроса «Сопоставление пар» нужно минимум две полные пары.'

                elif qtype == Question.TYPE_TEXT:
                    if text_mode == Question.TEXT_MODE_SHORT and not correct_text:
                        error_msg = 'Для короткого текстового ответа укажите правильный эталонный текст.'

                if error_msg:
                    messages.error(request, error_msg)
                else:
                    q = question_form.save(commit=False)
                    q.poll = poll
                    q.order = poll.questions.count()
                    if qtype != Question.TYPE_TEXT:
                        q.text_mode = Question.TEXT_MODE_NONE
                        q.correct_text = ''
                    q.save()

                    if qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
                        for idx, o in enumerate(options):
                            if o['text']:
                                Option.objects.create(
                                    question=q, text=o['text'], order=idx,
                                    is_correct=(o['is_correct'] if poll.form_type == Poll.FORM_TEST else False)
                                )
                    elif qtype == Question.TYPE_ORDER:
                        clean = [o for o in options if o['text']]
                        indexed = list(enumerate(clean))
                        indexed.sort(key=lambda pair: (pair[1]['order_num'], pair[0]))
                        for pos, (_, o) in enumerate(indexed):
                            Option.objects.create(question=q, text=o['text'], order=pos)
                    elif qtype == Question.TYPE_PAIR:
                        pos = 0
                        for o in options:
                            if o['text'] and o['pair_match']:
                                Option.objects.create(
                                    question=q, text=o['text'], pair_match=o['pair_match'], order=pos
                                )
                                pos += 1

                    messages.success(request, 'Вопрос добавлен.')
                    return redirect('poll_edit', pk=poll.pk)
            else:
                errs = []
                for fname, ferrs in question_form.errors.items():
                    for e in ferrs:
                        errs.append(f"{fname}: {e}")
                messages.error(request, 'Ошибка в форме вопроса: ' + '; '.join(errs))

    return render(request, 'polls/poll_edit.html', {
        'poll': poll,
        'form': poll_form,
        'qform': question_form,
        'prev_options': prev_options,
        'prev_qtype': prev_qtype,
        'locked': locked,
    })


@login_required
def question_edit(request, poll_pk, q_pk):
    poll = get_object_or_404(Poll, pk=poll_pk, owner=request.user)
    question = get_object_or_404(Question, pk=q_pk, poll=poll)

    if poll.responses.filter(submitted_at__isnull=False).exists():
        messages.error(request, 'Форма уже имеет ответы. Редактирование вопросов заблокировано — создайте копию.')
        return redirect('poll_edit', pk=poll.pk)

    def collect_options():
        option_indices = []
        for key in request.POST.keys():
            if key.startswith('opt_text_'):
                idx_part = key.replace('opt_text_', '')
                if idx_part.isdigit():
                    option_indices.append(int(idx_part))
        opts = []
        for idx in sorted(option_indices):
            order_raw = request.POST.get(f'opt_order_{idx}', '').strip()
            order_num = int(order_raw) if order_raw.isdigit() and int(order_raw) > 0 else idx + 1
            opts.append({
                'id': request.POST.get(f'opt_id_{idx}', ''),
                'text': request.POST.get(f'opt_text_{idx}', '').strip(),
                'is_correct': f'opt_correct_{idx}' in request.POST,
                'pair_match': request.POST.get(f'opt_pair_{idx}', '').strip(),
                'order_num': order_num,
            })
        return opts

    if request.method == 'POST':
        form = QuestionForm(request.POST, instance=question)
        options = collect_options()

        if form.is_valid():
            qtype = form.cleaned_data['qtype']
            text_mode = form.cleaned_data.get('text_mode', Question.TEXT_MODE_NONE)
            correct_text = (form.cleaned_data.get('correct_text') or '').strip()
            error_msg = None

            if qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
                clean = [(o['id'], o['text'], o['is_correct']) for o in options if o['text']]
                if len(clean) < 2:
                    error_msg = 'Для вопроса с вариантами нужно минимум два варианта ответа.'
                elif poll.form_type == Poll.FORM_TEST and qtype == Question.TYPE_SINGLE:
                    cnt_correct = sum(1 for _, _, c in clean if c)
                    if cnt_correct == 0:
                        error_msg = 'Отметьте правильный вариант галочкой «Верный».'
                    elif cnt_correct > 1:
                        error_msg = 'Для вопроса с одним вариантом можно отметить только один правильный ответ.'
                elif poll.form_type == Poll.FORM_TEST and qtype == Question.TYPE_MULTIPLE:
                    if sum(1 for _, _, c in clean if c) == 0:
                        error_msg = 'Отметьте хотя бы один правильный вариант.'
            elif qtype == Question.TYPE_ORDER:
                clean = [o for o in options if o['text']]
                if len(clean) < 2:
                    error_msg = 'Для вопроса «Порядок действий» нужно минимум два элемента.'
            elif qtype == Question.TYPE_PAIR:
                clean = [o for o in options if o['text'] and o['pair_match']]
                if len(clean) < 2:
                    error_msg = 'Для вопроса «Сопоставление пар» нужно минимум две полные пары.'
            elif qtype == Question.TYPE_TEXT:
                if text_mode == Question.TEXT_MODE_SHORT and not correct_text:
                    error_msg = 'Для короткого текстового ответа укажите эталон.'

            if error_msg:
                messages.error(request, error_msg)
            else:
                q = form.save(commit=False)
                if qtype != Question.TYPE_TEXT:
                    q.text_mode = Question.TEXT_MODE_NONE
                    q.correct_text = ''
                q.save()

                if qtype == Question.TYPE_TEXT:
                    q.options.all().delete()
                elif qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
                    kept = []
                    for idx, o in enumerate(options):
                        if not o['text']:
                            continue
                        opt = None
                        if o['id'] and str(o['id']).isdigit():
                            opt = Option.objects.filter(id=int(o['id']), question=q).first()
                        if opt:
                            opt.text = o['text']
                            opt.is_correct = (o['is_correct'] if poll.form_type == Poll.FORM_TEST else False)
                            opt.order = idx
                            opt.pair_match = ''
                            opt.save()
                        else:
                            opt = Option.objects.create(
                                question=q, text=o['text'], order=idx,
                                is_correct=(o['is_correct'] if poll.form_type == Poll.FORM_TEST else False)
                            )
                        kept.append(opt.id)
                    q.options.exclude(id__in=kept).delete()
                elif qtype == Question.TYPE_ORDER:
                    q.options.all().delete()
                    clean = [o for o in options if o['text']]
                    indexed = list(enumerate(clean))
                    indexed.sort(key=lambda pair: (pair[1]['order_num'], pair[0]))
                    for pos, (_, o) in enumerate(indexed):
                        Option.objects.create(question=q, text=o['text'], order=pos)
                elif qtype == Question.TYPE_PAIR:
                    kept = []
                    for idx, o in enumerate(options):
                        if not (o['text'] and o['pair_match']):
                            continue
                        opt = None
                        if o['id'] and str(o['id']).isdigit():
                            opt = Option.objects.filter(id=int(o['id']), question=q).first()
                        if opt:
                            opt.text = o['text']
                            opt.pair_match = o['pair_match']
                            opt.order = idx
                            opt.is_correct = False
                            opt.save()
                        else:
                            opt = Option.objects.create(question=q, text=o['text'], pair_match=o['pair_match'], order=idx)
                        kept.append(opt.id)
                    q.options.exclude(id__in=kept).delete()

                messages.success(request, 'Вопрос обновлён.')
                return redirect('poll_edit', pk=poll.pk)
        else:
            errs = []
            for fname, ferrs in form.errors.items():
                for e in ferrs:
                    errs.append(f"{fname}: {e}")
            messages.error(request, 'Ошибка в форме: ' + '; '.join(errs))
    else:
        form = QuestionForm(instance=question)
        options = [
            {
                'id': o.id,
                'text': o.text,
                'is_correct': o.is_correct,
                'pair_match': o.pair_match,
                'order_num': o.order + 1,
            }
            for o in question.options.all().order_by('order', 'id')
        ]

    return render(request, 'polls/question_edit.html', {
        'poll': poll,
        'question': question,
        'form': form,
        'options': options,
    })


@login_required
def question_delete(request, poll_pk, q_pk):
    poll = get_object_or_404(Poll, pk=poll_pk, owner=request.user)
    question = get_object_or_404(Question, pk=q_pk, poll=poll)
    if request.method == 'POST':
        if poll.responses.filter(submitted_at__isnull=False).exists():
            messages.error(request, 'Нельзя удалять вопросы после первых ответов. Создайте копию.')
        else:
            question.delete()
            messages.success(request, 'Вопрос удалён.')
    return redirect('poll_edit', pk=poll.pk)


@login_required
def poll_delete(request, pk):
    poll = get_object_or_404(Poll, pk=pk, owner=request.user)
    if request.method == 'POST':
        poll.delete()
        messages.success(request, 'Форма удалена.')
        return redirect('poll_list')
    return render(request, 'polls/poll_confirm_delete.html', {'poll': poll})


@login_required
def poll_publish(request, pk):
    poll = get_object_or_404(Poll, pk=pk, owner=request.user)
    if request.method == 'POST':
        if not poll.questions.exists():
            messages.error(request, 'Нельзя опубликовать форму без вопросов.')
            return redirect('poll_edit', pk=poll.pk)
        for q in poll.questions.all():
            if q.qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE) and q.options.count() < 2:
                messages.error(request, f'В вопросе «{q.text}» нужно минимум два варианта.')
                return redirect('poll_edit', pk=poll.pk)
            if q.qtype == Question.TYPE_ORDER and q.options.count() < 2:
                messages.error(request, f'В вопросе «{q.text}» (порядок) нужно минимум два элемента.')
                return redirect('poll_edit', pk=poll.pk)
            if q.qtype == Question.TYPE_PAIR and q.options.count() < 2:
                messages.error(request, f'В вопросе «{q.text}» (пары) нужно минимум две пары.')
                return redirect('poll_edit', pk=poll.pk)
            if poll.form_type == Poll.FORM_TEST and q.qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
                if not q.options.filter(is_correct=True).exists():
                    messages.error(request, f'В вопросе «{q.text}» не отмечен правильный ответ.')
                    return redirect('poll_edit', pk=poll.pk)
        if not poll.slug:
            base = slugify(poll.title) or 'poll'
            poll.slug = f"{base}-{uuid.uuid4().hex[:6]}"
        poll.status = Poll.STATUS_PUBLISHED
        poll.save()
        messages.success(request, 'Форма опубликована.')
    return redirect('poll_edit', pk=poll.pk)


@login_required
def poll_close(request, pk):
    poll = get_object_or_404(Poll, pk=pk, owner=request.user)
    if request.method == 'POST':
        poll.status = Poll.STATUS_CLOSED
        poll.save()
        messages.success(request, 'Приём ответов закрыт.')
    return redirect('poll_edit', pk=poll.pk)


def _get_attempt(request, poll):
    att_id = request.session.get(f'attempt_{poll.slug}')
    if not att_id:
        return None
    return Response.objects.filter(pk=att_id, poll=poll).first()


def poll_take(request, slug):
    poll = get_object_or_404(Poll, slug=slug)
    if poll.status == Poll.STATUS_DRAFT:
        raise Http404

    if poll.status == Poll.STATUS_CLOSED:
        return render(request, 'polls/poll_closed.html', {'poll': poll})

    # --- ПРОВЕРКА ДОСТУПА: гость или только зарегистрированные ---
    if poll.require_auth and not request.user.is_authenticated:
        return render(request, 'polls/poll_gate.html', {
            'poll': poll,
            'require_auth': True,
        })

    if not poll.require_auth and not request.user.is_authenticated:
        guest_key = f'guest_ok_{poll.slug}'
        if not request.session.get(guest_key):
            if request.method == 'POST' and request.POST.get('action') == 'guest':
                request.session[guest_key] = True
                return redirect('poll_take', slug=poll.slug)
            return render(request, 'polls/poll_gate.html', {
                'poll': poll,
                'require_auth': False,
            })

    response = _get_attempt(request, poll)
    now = timezone.now()

    if response and response.submitted_at:
        percent = round(response.score / response.max_score * 100) if response.max_score > 0 else 0
        return render(request, 'polls/poll_thanks.html', {
            'poll': poll, 'response': response, 'percent': percent, 'already': True
        })

    has_timer = (poll.form_type == Poll.FORM_TEST and poll.duration_minutes and poll.duration_minutes > 0)

    if has_timer and not response and request.method == 'GET':
        return render(request, 'polls/poll_start.html', {'poll': poll})

    if has_timer and not response and request.method == 'POST' and request.POST.get('action') == 'start':
        response = Response.objects.create(
            poll=poll,
            user=request.user if request.user.is_authenticated else None,
            started_at=now,
            expires_at=now + timedelta(minutes=poll.duration_minutes),
        )
        request.session[f'attempt_{poll.slug}'] = response.pk
        return redirect('poll_take', slug=poll.slug)

    if has_timer and response and response.expires_at and now > response.expires_at:
        return render(request, 'polls/poll_timeout.html', {'poll': poll, 'response': response})

    questions = list(poll.questions.all())
    errors = {}
    rendered_questions = []

    for q in questions:
        opts = list(q.options.all())
        item = {'q': q, 'single': [], 'pair_left': [], 'pair_right': [], 'order_items': []}
        if q.qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
            item['single'] = opts
        elif q.qtype == Question.TYPE_ORDER:
            random.shuffle(opts)
            item['order_items'] = opts
        elif q.qtype == Question.TYPE_PAIR:
            left = opts[:]
            random.shuffle(left)
            right_texts = [o.pair_match for o in opts]
            random.shuffle(right_texts)
            item['pair_left'] = left
            item['pair_right'] = right_texts
        rendered_questions.append(item)

    if request.method == 'POST' and request.POST.get('action') != 'start':
        if has_timer and response and response.expires_at and now > response.expires_at:
            return render(request, 'polls/poll_timeout.html', {'poll': poll, 'response': response})

        valid = True
        for q in questions:
            if q.required:
                if q.qtype == Question.TYPE_TEXT:
                    if not request.POST.get(f'q_{q.id}', '').strip():
                        errors[q.id] = 'Этот вопрос обязателен'
                        valid = False
                elif q.qtype == Question.TYPE_ORDER:
                    if not request.POST.get(f'q_{q.id}_order', '').strip():
                        errors[q.id] = 'Расставьте элементы по порядку'
                        valid = False
                elif q.qtype == Question.TYPE_PAIR:
                    pairs = request.POST.getlist(f'q_{q.id}_pair')
                    if not pairs or len([p for p in pairs if p]) < q.options.count():
                        errors[q.id] = 'Сопоставьте все элементы'
                        valid = False
                else:
                    if not request.POST.getlist(f'q_{q.id}'):
                        errors[q.id] = 'Выберите ответ'
                        valid = False

        if valid:
            if not response:
                response = Response.objects.create(
                    poll=poll,
                    user=request.user if request.user.is_authenticated else None,
                    started_at=now,
                    expires_at=(now + timedelta(minutes=poll.duration_minutes)) if has_timer else None,
                )
                request.session[f'attempt_{poll.slug}'] = response.pk

            score = 0.0
            max_score = 0.0
            response.submitted_at = now

            for q in questions:
                ans = Answer.objects.create(response=response, question=q)
                is_graded = (poll.form_type == Poll.FORM_TEST)

                if q.qtype == Question.TYPE_TEXT:
                    ans.text = request.POST.get(f'q_{q.id}', '').strip()
                    if is_graded:
                        if q.text_mode == Question.TEXT_MODE_SHORT and q.correct_text:
                            max_score += q.points
                            ok = ans.text.lower() == q.correct_text.strip().lower()
                            ans.is_correct = ok
                            if ok:
                                score += q.points
                        elif q.text_mode == Question.TEXT_MODE_MANUAL:
                            max_score += q.points
                            ans.is_correct = None
                        else:
                            ans.is_correct = None
                    ans.save()

                elif q.qtype in (Question.TYPE_SINGLE, Question.TYPE_MULTIPLE):
                    ids = request.POST.getlist(f'q_{q.id}')
                    ans.options.set(q.options.filter(id__in=ids))
                    if is_graded:
                        max_score += q.points
                        correct_ids = {str(o.id) for o in q.options.filter(is_correct=True)}
                        selected_ids = set(ids)
                        ok = bool(correct_ids) and (selected_ids == correct_ids)
                        ans.is_correct = ok
                        if ok:
                            score += q.points
                    ans.save()

                elif q.qtype == Question.TYPE_ORDER:
                    raw = request.POST.get(f'q_{q.id}_order', '')
                    submitted_ids = [x.strip() for x in raw.split(',') if x.strip()]
                    ans.payload = {'order': submitted_ids}
                    if is_graded:
                        max_score += q.points
                        correct_ids = [str(o.id) for o in q.options.order_by('order', 'id')]
                        ok = (submitted_ids == correct_ids)
                        ans.is_correct = ok
                        if ok:
                            score += q.points
                    ans.save()

                elif q.qtype == Question.TYPE_PAIR:
                    left_ids = request.POST.getlist(f'q_{q.id}_left_id')
                    chosen = request.POST.getlist(f'q_{q.id}_pair')
                    mapping = {}
                    for lid, val in zip(left_ids, chosen):
                        mapping[str(lid)] = val
                    ans.payload = {'pairs': mapping}
                    if is_graded:
                        max_score += q.points
                        ok = True
                        for o in q.options.all():
                            if mapping.get(str(o.id), '') != o.pair_match:
                                ok = False
                                break
                        ans.is_correct = ok
                        if ok:
                            score += q.points
                    ans.save()

            response.score = score
            response.max_score = max_score
            response.save()
            percent = round(score / max_score * 100) if max_score > 0 else 0
            return render(request, 'polls/poll_thanks.html', {
                'poll': poll, 'response': response, 'percent': percent
            })

    remaining_seconds = None
    if has_timer and response and response.expires_at:
        remaining_seconds = max(0, int((response.expires_at - now).total_seconds()))

    return render(request, 'polls/poll_take.html', {
        'poll': poll,
        'rendered_questions': rendered_questions,
        'errors': errors,
        'remaining_seconds': remaining_seconds,
        'response': response,
    })


@login_required
def poll_results(request, pk):
    poll = get_object_or_404(Poll, pk=pk, owner=request.user)
    responses = poll.responses.filter(submitted_at__isnull=False).order_by('-submitted_at')
    total = responses.count()
    locked = total > 0

    responses_data = []
    for resp in responses:
        if poll.form_type == Poll.FORM_TEST and resp.max_score > 0:
            percent = round(resp.score / resp.max_score * 100)
            if percent == 100:
                status_label, status_class = 'Отлично (100%)', 'text-bg-success'
            elif percent >= 60:
                status_label, status_class = f'Хорошо ({percent}%)', 'text-bg-warning'
            else:
                status_label, status_class = f'Не сдал ({percent}%)', 'text-bg-danger'
        else:
            percent = None
            status_label, status_class = 'Ответ получен', 'text-bg-secondary'
        responses_data.append({
            'response': resp,
            'username': resp.user.username if resp.user else 'Гость',
            'percent': percent,
            'status_label': status_label,
            'status_class': status_class,
        })

    results = []
    for q in poll.questions.all():
        item = {'question': q, 'total': 0, 'options': [], 'texts': []}
        if q.qtype == Question.TYPE_TEXT:
            item['texts'] = list(
                Answer.objects.filter(response__in=responses, question=q).exclude(text='').values_list('text', flat=True)
            )
            item['total'] = len(item['texts'])
        else:
            ans_qs = Answer.objects.filter(response__in=responses, question=q)
            item['total'] = ans_qs.count()
            total_safe = max(1, item['total'])
            for opt in Option.objects.filter(question=q).annotate(
                cnt=Count('answer', filter=Q(answer__response__in=responses))
            ).order_by('order', 'id'):
                opt.percentage = round(opt.cnt / total_safe * 100)
                item['options'].append(opt)
        results.append(item)

    return render(request, 'polls/poll_results.html', {
        'poll': poll,
        'total': total,
        'responses_data': responses_data,
        'results': results,
        'locked': locked,
    })


@login_required
@require_POST
def grade_answer(request, answer_id):
    ans = get_object_or_404(Answer, pk=answer_id)
    poll = ans.response.poll
    if poll.owner != request.user:
        raise Http404

    decision = request.POST.get('decision')
    points = ans.question.points or 1

    if decision == 'correct' and ans.is_correct is not True:
        ans.is_correct = True
        ans.save()
        ans.response.score += points
        ans.response.save()
    elif decision == 'wrong' and ans.is_correct is not False:
        if ans.is_correct is True:
            ans.response.score -= points
        ans.is_correct = False
        ans.save()
        ans.response.save()

    return redirect('poll_results', pk=poll.pk)