import requests
import json
import telebot
import time
from flask import Flask, jsonify, send_from_directory, request, session
from threading import Thread, Lock
import logging
import os
from datetime import datetime
import secrets
import sqlite3

# Configuração de logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configurações do Bot - USE VARIÁVEIS DE AMBIENTE
API_TOKEN = os.environ.get('API_TOKEN', '7395466317:AAHYt5NVkKeqE4n5rw8pqdNytq8-523mXxc')
CHAT_ID = os.environ.get('CHAT_ID', '1123585500')
ADMIN_IDS = os.environ.get('ADMIN_IDS', '1123585500').split(',')

# Inicialização
bot = telebot.TeleBot(API_TOKEN)
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'sua_chave_secreta_muito_segura_aqui')

# Banco de dados
def init_db():
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS users
                 (user_id TEXT PRIMARY KEY, 
                  username TEXT,
                  first_name TEXT,
                  last_name TEXT,
                  photo_url TEXT,
                  is_active INTEGER DEFAULT 1,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS access_keys
                 (key TEXT PRIMARY KEY,
                  created_by TEXT,
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                  is_used INTEGER DEFAULT 0,
                  used_by TEXT,
                  used_at TIMESTAMP)''')
    conn.commit()
    conn.close()

init_db()

# Estado global
estado_lock = Lock()
analise_sinal = False
entrada = 0
max_gale = 2
resultado = []
check_resultado = []
cor_sinal = ''
cores = []

# Placar
placar = {
    'win_primeira': 0,
    'win_gale1': 0,
    'win_gale2': 0,
    'win_branco': 0,
    'loss': 0,
    'consecutivas': 0,
    'max_consecutivas': 0,
    'sinais_hoje': 0
}

# Estado para o site
estado_site = {
    'sinal_ativo': False,
    'ultimo_sinal': None,
    'online': True,
    'historico_sinais': [],
    'ultima_atualizacao': None,
    'placar': placar.copy(),
    'usuarios_online': 0
}

# Funções do banco de dados
def get_user(user_id):
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("SELECT * FROM users WHERE user_id = ?", (user_id,))
    user = c.fetchone()
    conn.close()
    
    if user:
        return {
            'user_id': user[0],
            'username': user[1],
            'first_name': user[2],
            'last_name': user[3],
            'photo_url': user[4],
            'is_active': user[5],
            'created_at': user[6]
        }
    return None

def save_user(user_data):
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute('''INSERT OR REPLACE INTO users 
                 (user_id, username, first_name, last_name, photo_url, is_active) 
                 VALUES (?, ?, ?, ?, ?, ?)''',
              (user_data['id'], user_data.get('username'), 
               user_data.get('first_name'), user_data.get('last_name'),
               user_data.get('photo_url'), 1))
    conn.commit()
    conn.close()

def create_access_key(admin_id):
    key = secrets.token_hex(16)
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("INSERT INTO access_keys (key, created_by) VALUES (?, ?)", 
              (key, admin_id))
    conn.commit()
    conn.close()
    return key

def use_access_key(key, user_id):
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("SELECT * FROM access_keys WHERE key = ? AND is_used = 0", (key,))
    access_key = c.fetchone()
    
    if access_key:
        c.execute("UPDATE access_keys SET is_used = 1, used_by = ?, used_at = CURRENT_TIMESTAMP WHERE key = ?", 
                  (user_id, key))
        conn.commit()
        conn.close()
        return True
    
    conn.close()
    return False

def get_access_keys(admin_id):
    conn = sqlite3.connect('users.db')
    c = conn.cursor()
    c.execute("SELECT * FROM access_keys WHERE created_by = ? ORDER BY created_at DESC LIMIT 10", (admin_id,))
    keys = c.fetchall()
    conn.close()
    
    result = []
    for key in keys:
        result.append({
            'key': key[0],
            'created_by': key[1],
            'created_at': key[2],
            'is_used': key[3],
            'used_by': key[4],
            'used_at': key[5]
        })
    return result

# Servir arquivos estáticos
@app.route('/')
def serve_index():
    return send_from_directory('.', 'index.html')

@app.route('/<path:path>')
def serve_static(path):
    return send_from_directory('.', path)

# API endpoints para o site
@app.route('/api/status')
def get_status():
    with estado_lock:
        # Calcular sinais de hoje
        hoje = datetime.now().strftime('%d/%m/%Y')
        sinais_hoje = len([s for s in estado_site['historico_sinais'] 
                          if s.get('data_completa', '').startswith(hoje.split('/')[0])])
        estado_site['placar']['sinais_hoje'] = sinais_hoje
        
        return jsonify({
            'online': estado_site['online'],
            'sinal_ativo': estado_site['sinal_ativo'],
            'ultimo_sinal': estado_site['ultimo_sinal'],
            'ultima_atualizacao': estado_site['ultima_atualizacao'],
            'placar': estado_site['placar'],
            'historico_sinais': estado_site['historico_sinais'][-20:],  # Últimos 20 sinais
            'timestamp': time.time(),
            'usuarios_online': estado_site['usuarios_online']
        })

@app.route('/api/auth/telegram', methods=['POST'])
def auth_telegram():
    data = request.json
    
    if not data or not data.get('access_key'):
        return jsonify({'success': False, 'error': 'Dados inválidos'})
    
    # Verificar chave de acesso
    if not use_access_key(data.get('access_key'), data.get('id')):
        return jsonify({'success': False, 'error': 'Chave de acesso inválida ou já utilizada'})
    
    # Salvar usuário
    save_user(data)
    
    # Criar sessão
    session['user_id'] = data['id']
    session['username'] = data.get('username')
    session['first_name'] = data.get('first_name')
    session['photo_url'] = data.get('photo_url')
    
    estado_site['usuarios_online'] += 1
    
    return jsonify({'success': True, 'user': data})

@app.route('/api/auth/check')
def check_auth():
    user_id = session.get('user_id')
    if user_id:
        user = get_user(user_id)
        if user:
            return jsonify({'authenticated': True, 'user': user})
    
    return jsonify({'authenticated': False})

@app.route('/api/auth/logout')
def logout():
    estado_site['usuarios_online'] = max(0, estado_site['usuarios_online'] - 1)
    session.clear()
    return jsonify({'success': True})

@app.route('/api/historico_sinais')
def get_historico_sinais():
    with estado_lock:
        return jsonify(estado_site['historico_sinais'][-10:])

@app.route('/api/ultimos_resultados')
def get_ultimos_resultados():
    try:
        # Usar a API real da Blaze
        req = requests.get('https://blaze.com/api/roulette_games/recent', timeout=10)
        a = json.loads(req.content)
        resultados = []
        
        for jogo in a:
            numero = jogo['roll']
            if numero >= 1 and numero <= 7:
                cor = 'V'
                emoji = '🔴'
            elif numero >= 8 and numero <= 14:
                cor = 'P'
                emoji = '⚫'
            else:
                cor = 'B'
                emoji = '⚪'
            
            resultados.append({
                'numero': numero,
                'cor': cor,
                'emoji': emoji,
                'hora': jogo.get('created_at', '')[:19] if 'created_at' in jogo else datetime.now().strftime('%H:%M:%S')
            })
        
        return jsonify(resultados)
    except Exception as e:
        logger.error(f"Erro ao buscar resultados: {e}")
        # Retornar dados simulados em caso de erro
        return jsonify([
            {'numero': 5, 'cor': 'V', 'emoji': '🔴', 'hora': datetime.now().strftime('%H:%M:%S')},
            {'numero': 12, 'cor': 'P', 'emoji': '⚫', 'hora': datetime.now().strftime('%H:%M:%S')},
            {'numero': 0, 'cor': 'B', 'emoji': '⚪', 'hora': datetime.now().strftime('%H:%M:%S')}
        ])

# Comandos do Bot Telegram
@bot.message_handler(commands=['start'])
def send_welcome(message):
    user = message.from_user
    user_info = f"👤 ID: {user.id}\n"
    user_info += f"📛 Nome: {user.first_name}\n"
    if user.last_name:
        user_info += f"📖 Sobrenome: {user.last_name}\n"
    if user.username:
        user_info += f"🔗 Username: @{user.username}\n"
    
    welcome_text = f"🤖 *Bem-vindo ao IA Hacker* 🤖\n\n{user_info}\n"
    welcome_text += "🔐 Use nosso site para acessar os sinais ao vivo!\n"
    welcome_text += "📊 Sistema profissional de análise em tempo real"
    
    bot.send_message(message.chat.id, welcome_text, parse_mode='Markdown')

@bot.message_handler(commands=['gerarchave'])
def generate_key(message):
    user_id = str(message.from_user.id)
    
    if user_id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "❌ *Acesso Negado*\nApenas administradores podem gerar chaves.", parse_mode='Markdown')
        return
    
    key = create_access_key(user_id)
    
    key_message = f"🔑 *CHAVE DE ACESSO GERADA* 🔑\n\n"
    key_message += f"📋 Chave: `{key}`\n"
    key_message += f"⏰ Validade: Ilimitada\n"
    key_message += f"👤 Criada por: {message.from_user.first_name}\n\n"
    key_message += f"🔗 Compartilhe esta chave com usuários autorizados."
    
    bot.send_message(message.chat.id, key_message, parse_mode='Markdown')

@bot.message_handler(commands=['minhaschaves'])
def my_keys(message):
    user_id = str(message.from_user.id)
    
    if user_id not in ADMIN_IDS:
        bot.send_message(message.chat.id, "❌ *Acesso Negado*", parse_mode='Markdown')
        return
    
    keys = get_access_keys(user_id)
    
    if not keys:
        bot.send_message(message.chat.id, "📭 Nenhuma chave gerada ainda.")
        return
    
    keys_message = f"🔑 *ÚLTIMAS CHAVES GERADAS* 🔑\n\n"
    
    for i, key in enumerate(keys, 1):
        status = "✅ USADA" if key['is_used'] else "🟢 DISPONÍVEL"
        keys_message += f"{i}. `{key['key']}` - {status}\n"
        if key['is_used'] and key['used_by']:
            keys_message += f"   👤 Usada por: {key['used_by']}\n"
        keys_message += f"   ⏰ Criada: {key['created_at'][:19]}\n\n"
    
    bot.send_message(message.chat.id, keys_message, parse_mode='Markdown')

@bot.message_handler(commands=['admin'])
def admin_panel(message):
    user_id = str(message.from_user.id)
    
    if user_id not in ADMIN_IDS:
        return
    
    admin_text = f"👑 *PAINEL ADMINISTRATIVO* 👑\n\n"
    admin_text += f"📊 Sistema IA Hacker\n"
    admin_text += f"👥 Usuários online: {estado_site['usuarios_online']}\n"
    admin_text += f"🎯 Sinais hoje: {placar['sinais_hoje']}\n\n"
    admin_text += f"🔧 *Comandos Disponíveis:*\n"
    admin_text += f"/gerarchave - Gerar nova chave de acesso\n"
    admin_text += f"/minhaschaves - Listar minhas chaves\n"
    admin_text += f"/status - Status do sistema\n"
    
    bot.send_message(message.chat.id, admin_text, parse_mode='Markdown')

@bot.message_handler(commands=['status'])
def system_status(message):
    user_id = str(message.from_user.id)
    
    if user_id not in ADMIN_IDS:
        return
    
    with estado_lock:
        status_text = f"🤖 *STATUS DO SISTEMA* 🤖\n\n"
        status_text += f"🟢 Online: {estado_site['online']}\n"
        status_text += f"🎯 Sinal ativo: {estado_site['sinal_ativo']}\n"
        status_text += f"👥 Usuários: {estado_site['usuarios_online']}\n"
        status_text += f"📊 Sinais hoje: {placar['sinais_hoje']}\n"
        status_text += f"⏰ Última atualização: {estado_site['ultima_atualizacao']}\n\n"
        
        # Placar
        total = placar['win_primeira'] + placar['win_gale1'] + placar['win_gale2'] + placar['win_branco'] + placar['loss']
        assertividade = (total > 0) * ((placar['win_primeira'] + placar['win_gale1'] + placar['win_gale2'] + placar['win_branco']) / total * 100)
        
        status_text += f"📈 *PLACAR:*\n"
        status_text += f"✅ 1ª Entrada: {placar['win_primeira']}\n"
        status_text += f"🔄 Gale 1: {placar['win_gale1']}\n"
        status_text += f"⚡ Gale 2: {placar['win_gale2']}\n"
        status_text += f"⚪ Branco: {placar['win_branco']}\n"
        status_text += f"❌ Loss: {placar['loss']}\n"
        status_text += f"🎯 Assertividade: {assertividade:.1f}%\n"
        status_text += f"🔥 Consecutivas: {placar['consecutivas']}\n"
        status_text += f"🏆 Máximo: {placar['max_consecutivas']}"
    
    bot.send_message(message.chat.id, status_text, parse_mode='Markdown')

# SUAS FUNÇÕES ORIGINAIS - MODIFICADAS PARA INTEGRAR COM O SITE
def reset():
    global analise_sinal, entrada
    entrada = 0
    analise_sinal = False
    
    with estado_lock:
        estado_site['sinal_ativo'] = False
    logger.info("Sistema resetado")

def martingale():
    global entrada
    entrada += 1
    
    if entrada <= max_gale:
        mensagem = f"⚠️ atenção a todos {entrada} ⚠️"
        bot.send_message(CHAT_ID, text=mensagem)
        
        # ATUALIZAR MARTINGALE NO SITE
        with estado_lock:
            if estado_site['ultimo_sinal']:
                estado_site['ultimo_sinal']['martingale'] = entrada
                estado_site['ultima_atualizacao'] = datetime.now().strftime('%H:%M:%S')
        
        logger.info(f"Martingale {entrada} enviado")
    else:
        loss()
        reset()
    return

def api():
    global resultado
    try:
        # API da Blaze
        req = requests.get('https://blaze.com/api/roulette_games/recent', timeout=10)
        a = json.loads(req.content)
        jogo = [x['roll'] for x in a]
        resultado = jogo
        return jogo
    except Exception as e:
        logger.error(f"Erro na API: {e}")
        # Retornar dados simulados em caso de erro
        resultado = [5, 12, 0, 8, 3, 15, 2, 10, 7, 1]
        return resultado

def calcular_assertividade():
    total = placar['win_primeira'] + placar['win_gale1'] + placar['win_gale2'] + placar['win_branco'] + placar['loss']
    if total == 0:
        return 0.00
    return ((placar['win_primeira'] + placar['win_gale1'] + placar['win_gale2'] + placar['win_branco']) / total) * 100

def atualizar_placar_site():
    """Atualizar placar no estado do site"""
    with estado_lock:
        estado_site['placar'] = placar.copy()

def win(tipo="primeira"):
    if tipo == "branco":
        placar['win_branco'] += 1
        bot.send_message(CHAT_ID, text="⚪️ Win no Branco")
    elif tipo == "gale1":
        placar['win_gale1'] += 1
        bot.send_message(CHAT_ID, text="✅ Win Gale 1")
    elif tipo == "gale2":
        placar['win_gale2'] += 1
        bot.send_message(CHAT_ID, text="✅ Win Gale 2")
    else:
        placar['win_primeira'] += 1
        bot.send_message(CHAT_ID, text="✅")
    
    placar['consecutivas'] += 1
    
    # Atualizar máximo de consecutivas
    if placar['consecutivas'] > placar['max_consecutivas']:
        placar['max_consecutivas'] = placar['consecutivas']
    
    atualizar_placar_site()
    
    # ATUALIZAR RESULTADO NO SITE
    with estado_lock:
        estado_site['sinal_ativo'] = False
        if estado_site['ultimo_sinal']:
            estado_site['ultimo_sinal']['resultado'] = f'WIN_{tipo.upper()}'
            estado_site['ultimo_sinal']['finalizado'] = True
            estado_site['ultima_atualizacao'] = datetime.now().strftime('%H:%M:%S')
    
    logger.info(f"WIN - Sinal finalizado - Tipo: {tipo}")
    reset()
    return 

def loss():
    placar['loss'] += 1
    placar['consecutivas'] = 0
    
    bot.send_message(CHAT_ID, text="❌")
    atualizar_placar_site()
    
    # ATUALIZAR RESULTADO NO SITE
    with estado_lock:
        estado_site['sinal_ativo'] = False
        if estado_site['ultimo_sinal']:
            estado_site['ultimo_sinal']['resultado'] = 'LOSS'
            estado_site['ultimo_sinal']['finalizado'] = True
            estado_site['ultima_atualizacao'] = datetime.now().strftime('%H:%M:%S')
    
    logger.info("LOSS - Sinal finalizado")
    reset()
    return

def correcao(results, color):
    # SE BRANCO SAIU - WIN IMEDIATO (PROTEÇÃO)
    if results[0:1] == ['B']:
        win("branco")
        return
    
    if results[0:1] == ['P'] and color == '⚫️':
        if entrada == 0:
            win("primeira")
        elif entrada == 1:
            win("gale1")
        elif entrada == 2:
            win("gale2")
        return
    
    elif results[0:1] == ['V'] and color == '🛑':
        if entrada == 0:
            win("primeira")
        elif entrada == 1:
            win("gale1")
        elif entrada == 2:
            win("gale2")
        return
    
    elif results[0:1] == ['P'] and color == '🛑':
        martingale()
        return
    
    elif results[0:1] == ['V'] and color == '⚫️':
        martingale()
        return

def enviar_sinal(cor, padrao):
    """Sua função original modificada para enviar para site também"""
    global analise_sinal, cor_sinal
    
    # Enviar para Telegram (SUA MENSAGEM ORIGINAL)
    mensagem_telegram = f'''
🚨sinal encontrado🚨

⏯️ Padrão: {padrao}

💶entrar no {cor}

🦾proteger no ⚪️

🐓2 martingale: (opcional)'''
    
    bot.send_message(CHAT_ID, text=mensagem_telegram)
    
    # Atualizar estado para o site
    sinal_data = {
        'id': len(estado_site['historico_sinais']) + 1,
        'padrao': padrao,
        'cor': cor,
        'timestamp': datetime.now().strftime('%H:%M:%S'),
        'data_completa': datetime.now().strftime('%d/%m/%Y %H:%M:%S'),
        'martingale': 0,  # Iniciar com 0
        'resultado': None,  # Iniciar sem resultado
        'finalizado': False,
        'status': 'ATIVO'
    }
    
    with estado_lock:
        estado_site.update({
            'sinal_ativo': True,
            'ultimo_sinal': sinal_data,
            'ultima_atualizacao': datetime.now().strftime('%H:%M:%S')
        })
        estado_site['historico_sinais'].append(sinal_data)
        # Manter apenas últimos 50 sinais no histórico
        if len(estado_site['historico_sinais']) > 50:
            estado_site['historico_sinais'] = estado_site['historico_sinais'][-50:]
    
    analise_sinal = True
    cor_sinal = cor
    logger.info(f"Sinal enviado - Padrão: {padrao}, Cor: {cor}")
    return

def estrategy(resultado):
    global analise_sinal, cor_sinal, cores
    
    cores = []
    for x in resultado:
        if x >= 1 and x <= 7:
            color = 'V'
            cores.append(color)
        elif x >= 8 and x <= 14:
            color = 'P'
            cores.append(color)
        else:
            color = 'B'
            cores.append(color)
    
    logger.info(f"Últimas cores: {cores}")
    
    if analise_sinal == True:
        correcao(cores, cor_sinal)
    else:
        # ESTRATÉGIAS ORIGINAIS
        if len(cores) >= 4 and cores[0:4] == ['P','P','P','P']:
            cor_sinal = '🛑'
            padrao = '👻Ghost👻'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Ghost')
        
        elif len(cores) >= 3 and cores[0:3] == ['V','V','V']:
            cor_sinal = '⚫️'
            padrao = '👑King👑'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - King')  
        
        elif len(cores) >= 2 and cores[0:2] == ['V','P']:
            cor_sinal = '⚫️'
            padrao = '🥷🏽Samurai🥷🏽'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Samurai')
        
        # NOVAS ESTRATÉGIAS VERMELHO (3)
        elif len(cores) >= 5 and cores[0:5] == ['P','V','P','V','P']:
            cor_sinal = '🛑'
            padrao = '🔥Red Dragon🔥'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Red Dragon')
        
        elif len(cores) >= 4 and cores[0:4] == ['V','P','V','P']:
            cor_sinal = '🛑'
            padrao = '🎯Red Sniper🎯'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Red Sniper')
        
        elif len(cores) >= 3 and cores[0:3] == ['P','P','V']:
            cor_sinal = '🛑'
            padrao = '⚡Red Thunder⚡'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Red Thunder')
        
        # NOVA ESTRATÉGIA PRETO (1)
        elif len(cores) >= 4 and cores[0:4] == ['V','V','P','V']:
            cor_sinal = '⚫️'
            padrao = '🕶️Black Panther🕶️'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Black Panther')
        
        # ESTRATÉGIAS BRANCO (2)
        elif len(cores) >= 3 and cores[0:3] == ['B','B','B']:
            cor_sinal = '⚪️'
            padrao = '❄️Triple White❄️'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Triple White')
        
        elif len(cores) >= 2 and cores[0:2] == ['B','B']:
            cor_sinal = '⚪️'
            padrao = '🌪️Double White🌪️'
            enviar_sinal(cor_sinal, padrao)
            print('sinal enviado - Double White')

def monitorar_blaze():
    """Função principal de monitoramento - SEU LOOP ORIGINAL"""
    logger.info("Iniciando monitoramento da Blaze...")
    bot.send_message(CHAT_ID, text="🤖 Bot IA Hacker iniciado com sucesso!")
    
    while True:
        try:
            api()
            
            if resultado != check_resultado:
                check_resultado[:] = resultado
                estrategy(resultado)
            
            # Atualizar timestamp do site
            with estado_lock:
                estado_site['ultima_atualizacao'] = datetime.now().strftime('%H:%M:%S')
                estado_site['online'] = True
            
            time.sleep(5)  # Verificar a cada 5 segundos
            
        except Exception as e:
            logger.error(f"Erro no monitoramento: {e}")
            with estado_lock:
                estado_site['online'] = False
            time.sleep(10)

def iniciar_bot():
    """Iniciar bot do Telegram em thread separada"""
    logger.info("Iniciando bot do Telegram...")
    try:
        bot.infinity_polling(timeout=60, long_polling_timeout=60)
    except Exception as e:
        logger.error(f"Erro no bot: {e}")
        time.sleep(30)
        iniciar_bot()  # Reiniciar bot em caso de erro

def iniciar_monitoramento():
    """Iniciar monitoramento em thread separada"""
    logger.info("Iniciando monitoramento...")
    time.sleep(10)  # Aguardar inicialização
    monitorar_blaze()

# Inicialização do sistema
def iniciar_sistema():
    print("=" * 60)
    print("🤖 SISTEMA IA HACKER - INICIANDO")
    print("=" * 60)
    print("✅ Usando sua API e Token")
    print("✅ Estratégias originais ativas")
    print("✅ 6 Novas estratégias adicionadas")
    print("✅ Sistema de login via Telegram")
    print("✅ Perfil do usuário com foto")
    print("✅ Sistema de chaves ADM")
    print("✅ Martingales e resultados no site")
    print("✅ Branco = WIN (Proteção)")
    print("✅ Sistema de placar detalhado")
    print("-" * 60)
    
    # Iniciar bot do Telegram em thread separada
    bot_thread = Thread(target=iniciar_bot)
    bot_thread.daemon = True
    bot_thread.start()
    
    # Iniciar monitoramento em thread separada
    monitor_thread = Thread(target=iniciar_monitoramento)
    monitor_thread.daemon = True
    monitor_thread.start()
    
    print("🌐 Servidor web iniciado")
    print("🤖 Bot Telegram funcionando")
    print("🔐 Sistema de autenticação ativo")
    print("👑 Painel administrativo disponível")
    print("🎯 Monitoramento Blaze ativo")
    print("📊 Sistema de placar detalhado")
    print("🎰 9 Estratégias ativas (3V/1P/2B/3O)")
    print("-" * 60)
    print("👑 COMANDOS ADMIN:")
    print("/admin - Painel administrativo")
    print("/gerarchave - Gerar chave de acesso")
    print("/minhaschaves - Listar chaves geradas")
    print("/status - Status do sistema")
    print("-" * 60)

if __name__ == "__main__":
    # Iniciar sistema em thread separada
    system_thread = Thread(target=iniciar_sistema)
    system_thread.daemon = True
    system_thread.start()
    
    # Iniciar servidor Flask
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port, debug=False, threaded=True)