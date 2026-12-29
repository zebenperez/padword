from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.db.models import OuterRef, Subquery

from .models import Project, ProjectUser, Waiter, Module, Menu, ProjectUserMenu, Thirdpart
from .models_lock import Lock, LockRecord


class AccountAdmin(UserAdmin):
    list_display = (*UserAdmin.list_display, 'date_joined')


admin.site.unregister(User)
admin.site.register(User, AccountAdmin)


class ProjectUserMenuTabular(admin.TabularInline):
    model = ProjectUserMenu
    extra = 1

class ProjectUserAdmin(admin.ModelAdmin):
    list_display = ('project', 'user')
    search_fields = ['project_uuid', 'username', 'project_name']
    inlines = [ProjectUserMenuTabular,]
    #filter_horizontal = ('menus_mod',)

    def get_search_results(self, request, queryset, search_term):
        if search_term:
            project_name = (
                Project.objects.filter(uuid=OuterRef('project_uuid'))
                .order_by()
                .values('name')[:1]
            )
            queryset = queryset.alias(project_name=Subquery(project_name))
        return super().get_search_results(request, queryset, search_term)

admin.site.register(ProjectUser, ProjectUserAdmin)

class WaiterAdmin(admin.ModelAdmin):
	list_display = ('project', 'user', 'view_cash')
	search_fields = ['project_uuid', 'username']

admin.site.register(Waiter, WaiterAdmin)

class ModuleAdmin(admin.ModelAdmin):
	list_display = ('code', 'name', 'desc')

class MenuAdmin(admin.ModelAdmin):
	list_display = ('code', 'name', 'url', 'ico', 'promo')

admin.site.register(Module, ModuleAdmin)
admin.site.register(Menu, MenuAdmin)

class LockAdmin(admin.ModelAdmin):
	list_display = ('uuid', 'alias', 'project_uuid', 'room')
	search_fields = ['project_uuid', 'uuid', 'alias']
	list_filter = ('project_uuid',)

admin.site.register(Lock, LockAdmin)

class LockRecordAdmin(admin.ModelAdmin):
	list_display = ('uuid', 'mac', 'notify_type', 'record_type', 'success', 'username', 'keyboard_pwd', 'electric_quantity', 'lock_date', 'server_date')
	search_fields = ['uuid']

admin.site.register(LockRecord, LockRecordAdmin)


class ProjectUserMenuAdmin(admin.ModelAdmin):
    list_display = ('project_user', 'menu', 'order')
    search_fields = ['project_user__username']

admin.site.register(ProjectUserMenu, ProjectUserMenuAdmin)

class ThirdpartAdmin(admin.ModelAdmin):
	list_display = ('name', 'desc')
	#search_fields = ['project_uuid', 'username']

admin.site.register(Thirdpart, ThirdpartAdmin)


