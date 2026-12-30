from django.shortcuts import render
from config.menus import MENU_AJUDA
from utils import user_display_name, user_role
from django.shortcuts import redirect
from carrocel.services import has_visible_carousels
from enquetes.services import popup_enquetes
import traceback


def home_view(request):
    if request.user.is_authenticated:
        request.session['apelido'] = user_display_name(request.user)
        request.session['user_uuid'] = request.user.last_name
        request.session['funcao'] = user_role(request)
        if has_visible_carousels(request):
            return redirect('carrocel:home')

    # Verificar o grupo do usuário
    user_groups = request.user.groups.values_list('name', flat=True) if request.user.is_authenticated else []
    # Obter a página atual
    current_page = request.resolver_match.url_name if request.resolver_match else None
    # Definir as opções do menu com base no grupo e na página atual
    menu_options = [MENU_AJUDA]


    # verifica todas as requisições
    # print("Requisições do usuário: ---------------------------------")
    # for req in request.__dict__.items():
    #     if type(req[1]) == dict:
    #         print(f"{req[0]}:")
    #         for key, value in req[1].items():
    #             print(f"   [{key}]: {value}")
    #     else:
    #         print(f"{req[0]}: {req[1]}")

    if not request.user.is_authenticated:
        # Define valores padrão para usuários não autenticados
        request.session['apelido'] = "Entrar"

    # Passar as opções do menu no contexto
    context = {
        'menu_options': menu_options,
        'poll_popup_queue': popup_enquetes(request),
        'show_enquete_messages': True,
    }

    # Passa a variável is_admin para o template
    return render(request, 'home.html', context)
