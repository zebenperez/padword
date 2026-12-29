from django import forms
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import render, redirect
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_POST

from padword.commons import show_exc, get_param, new_ui_slug
from padword.project_access import object_or_404
from .models import PWUser


def require_remote_user_admin(user):
    if not user.is_active or not (user.is_superuser or user.groups.filter(name='admins').exists()):
        raise PermissionDenied


class RemoteUserForm(forms.ModelForm):
    api_token = forms.CharField(max_length=255, required=False, strip=False, widget=forms.PasswordInput)

    class Meta:
        model = PWUser
        fields = ('uuid', 'name', 'email', 'language', 'place', 'category', 'project_uuid', 'api_token')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Never pass the stored credential back to the browser.
        self.initial.pop('api_token', None)
        for field in ('name', 'language', 'place', 'category'):
            self.fields[field].required = False

    def clean_api_token(self):
        return self.cleaned_data['api_token'] or self.instance.api_token


@login_required
@never_cache
def users(request):
    require_remote_user_admin(request.user)
    try:
        items = PWUser.objects.all()
        items = sorted(items, key=lambda x: '{}_{}'.format(x.project.name, x.name))
        return render(request, 'user_remote/users/users.html', {'items':items})
    except Exception as e:
        print(show_exc(e))
        return render(request, 'user_remote/users/users.html', {'items':PWUser.objects.all()})
        #return HttpResponse(show_exc(e))

@login_required
@never_cache
def user_search(request):
    require_remote_user_admin(request.user)
    try:
        name = get_param(request.GET, "s-name")
        if name == "":
            items = PWUser.objects.all()
        else:
            filters_to_search = ["name__icontains", "email__icontains"]
            items = PWUser.objects.none()

            for myfilter in filters_to_search:
                kwargs = {}
                if name != "":
                    kwargs[myfilter] = name
                items = items.union(PWUser.objects.filter(**kwargs))
#             list_uuids = Project.objects.filter(name__icontains = name).values_list('uuid', flat=True)
#             if list_uuids:
#                 items = items.union(PWUser.objects.filter(project_uuid__in = list(list_uuids)))
        return render(request, "user_remote/users/user-list.html", {'items': items})
    except Exception as e:
        print (show_exc(e))
        return render(request, 'user_remote/users/user-list.html', {'items':PWUser.objects.all()})
        #return JsonResponse({'results':[], 'error':1, 'error-msg':show_exc(e)})

@login_required
@never_cache
@require_http_methods(['GET', 'POST'])
@csrf_protect
@sensitive_post_parameters('api_token')
def user_form(request):
    require_remote_user_admin(request.user)
    obj_id = (request.POST if request.method == 'POST' else request.GET).get('obj_id')
    obj = object_or_404(PWUser, obj_id) if obj_id else PWUser(uuid=new_ui_slug(PWUser))
    form = RemoteUserForm(request.POST if request.method == 'POST' else None, instance=obj)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.updated_at = timezone.now()
        if obj.pk is None:
            obj.save()
        elif form.changed_data:
            obj.save(update_fields=[*form.changed_data, 'updated_at'])
        return redirect('users')
    return render(request, 'user_remote/users/user-form.html', {'form': form, 'obj': obj})

@login_required
@require_POST
@csrf_protect
def user_remove(request):
    require_remote_user_admin(request.user)
    object_or_404(PWUser, request.POST.get('obj_id')).delete()
    return redirect('users')

