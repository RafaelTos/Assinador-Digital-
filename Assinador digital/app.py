from flask import Flask, render_template, request, jsonify, redirect, url_for
import os
import shutil
import base64
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders

# --- Imports para a Mágica do PDF ---
from pypdf import PdfWriter, PdfReader
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
from PIL import Image

# ------------------------------------

app = Flask(__name__)

# --- Configurações (MUDE ISSO!) ---

# 1. Defina as pastas temporárias locais (onde o Python está rodando)
PASTA_UPLOADS = "temp_uploads"
PASTA_ASSINADOS = "temp_assinados"

# 2. Defina os caminhos de rede (Formato "Raw" com 'r' na frente)
#    A conta de usuário que roda este script Python DEVE ter permissão de escrita nessas pastas.
PASTA_MAP = {
    "principal": r"\\servidor\Termos_Assinados_Geral", # Um local geral para TODOS os termos
    "juridico": r"\\servidor\Juridico",
    "controladoria": r"\\servidor\Controladoria",
    "departamento_pessoal": r"\\servidor\Departamento Pessoal",
    "arquivo": r"\\servidor\Arquivo"
}

# 3. Configurações de Email
SMTP_SERVER = "smtp.suaempresa.com" # ex: smtp.office365.com
SMTP_PORT = 587
SMTP_USER = "sistema@suaempresa.com" # Um email de sistema
SMTP_PASS = "SuaSenhaSuperSecreta"
# ---------------------------------

# Cria as pastas temporárias se não existirem
os.makedirs(PASTA_UPLOADS, exist_ok=True)
os.makedirs(PASTA_ASSINADOS, exist_ok=True)


# PASSO 1: Página inicial para Upload e Seleção de Pastas
@app.route('/')
def index():
    return render_template('upload.html')


# PASSO 2: Recebe o Upload e redireciona para a página de assinatura
@app.route('/upload', methods=['POST'])
def upload_file():
    if 'file' not in request.files:
        return "Nenhum arquivo enviado!"
    
    file = request.files['file']
    if file.filename == '':
        return "Nenhum arquivo selecionado!"

    # Pega a lista de pastas selecionadas no formulário
    pastas_selecionadas = request.form.getlist('pastas')
    # Junta a lista com vírgula para passar para a próxima página
    pastas_str = ",".join(pastas_selecionadas)

    if file and file.filename.endswith('.pdf'):
        filepath = os.path.join(PASTA_UPLOADS, file.filename)
        file.save(filepath)
        # Passa o nome do arquivo E a lista de pastas para a página de assinatura
        return render_template('assinar.html', filename=file.filename, pastas_selecionadas=pastas_str)
    else:
        return "Erro: Por favor, envie um arquivo PDF."


# PASSO 3: Recebe a assinatura e faz todo o processamento
@app.route('/processar_assinatura', methods=['POST'])
def processar_assinatura():
    try:
        data = request.json
        signature_base64 = data['signature'].split(',')[1] # Remove o 'data:image/png;base64,'
        original_filename = data['filename']
        email_cliente = data['email']
        pastas_str = data['pastas'] # Recebe a string "juridico,arquivo"
        lista_pastas_destino = pastas_str.split(',') # Transforma em lista: ['juridico', 'arquivo']

        # Caminhos dos arquivos
        original_pdf_path = os.path.join(PASTA_UPLOADS, original_filename)
        temp_signature_img_path = os.path.join(PASTA_ASSINADOS, "temp_sig.png")
        temp_stamp_pdf_path = os.path.join(PASTA_ASSINADOS, "temp_stamp.pdf")
        
        # Nome do arquivo final
        nome_base, ext = os.path.splitext(original_filename)
        nome_arquivo_assinado = f"{nome_base}_assinado_por_{email_cliente.split('@')[0]}{ext}"
        final_pdf_path = os.path.join(PASTA_ASSINADOS, nome_arquivo_assinado)

        # 1. Decodificar e salvar a imagem da assinatura
        with open(temp_signature_img_path, "wb") as f:
            f.write(base64.b64decode(signature_base64))
        
        # Redimensiona a imagem
        img = Image.open(temp_signature_img_path)
        img = img.resize((150, 75)) # Ajuste o tamanho (largura, altura)
        img.save(temp_signature_img_path)

        # 2. Criar o PDF "carimbo" com a assinatura
        c = canvas.Canvas(temp_stamp_pdf_path, pagesize=A4)
        # Posição da Assinatura (Ajuste fino aqui!)
        # (0, 0) é o canto INFERIOR ESQUERDO
        x_pos = 140 # (aprox 5cm da esquerda)
        y_pos = 140 # (aprox 5cm de baixo)
        c.drawImage(temp_signature_img_path, x_pos, y_pos, width=150, height=75)
        c.save()

        # 3. Estampar o carimbo no PDF original
        reader = PdfReader(original_pdf_path)
        writer = PdfWriter()
        page = reader.pages[len(reader.pages) - 1] # Pega a última página
        stamp = PdfReader(temp_stamp_pdf_path).pages[0]
        page.merge_page(stamp)
        writer.append_pages_from_reader(reader)
        with open(final_pdf_path, "wb") as f:
            writer.write(f)

        # 4. Mover para a rede da empresa (A NOVA LÓGICA)
        
        # Primeiro, salva na pasta PRINCIPAL
        shutil.copy(final_pdf_path, os.path.join(PASTA_MAP["principal"], nome_arquivo_assinado))

        # Segundo, copia para todas as pastas selecionadas
        for pasta_nome in lista_pastas_destino:
            if pasta_nome in PASTA_MAP: # 'juridico', 'controladoria', etc.
                caminho_destino = PASTA_MAP[pasta_nome]
                try:
                    shutil.copy(final_pdf_path, os.path.join(caminho_destino, nome_arquivo_assinado))
                    print(f"Copiado para {caminho_destino}")
                except Exception as e:
                    print(f"ERRO ao copiar para {caminho_destino}: {e}")

        # 5. Enviar e-mail para a pessoa
        enviar_email_com_anexo(email_cliente, "Cópia do seu Termo de Uso Assinado", final_pdf_path)

        # 6. Limpar arquivos temporários
        os.remove(original_pdf_path)
        os.remove(temp_signature_img_path)
        os.remove(temp_stamp_pdf_path)
        os.remove(final_pdf_path) # Já foi copiado, não precisamos mais dele localmente

        return jsonify({"status": "sucesso", "message": "Termo assinado e enviado!"})

    except Exception as e:
        print(f"Erro no processamento: {e}")
        return jsonify({"status": "erro", "message": f"Ocorreu um erro interno: {e}"}), 500


def enviar_email_com_anexo(destinatario, assunto, caminho_anexo):
    # (Função de e-mail exatamente como na resposta anterior)
    de = SMTP_USER
    para = destinatario
    msg = MIMEMultipart()
    msg['From'] = de
    msg['To'] = para
    msg['Subject'] = assunto
    body = "Olá,\n\nSegue em anexo a cópia do documento assinado.\n\nAtenciosamente,\nSua Empresa"
    msg.attach(MIMEText(body, 'plain'))
    filename = os.path.basename(caminho_anexo)
    attachment = open(caminho_anexo, "rb")
    part = MIMEBase('application', 'octet-stream')
    part.set_payload((attachment).read())
    encoders.encode_base64(part)
    part.add_header('Content-Disposition', f"attachment; filename= {filename}")
    msg.attach(part)
    attachment.close()
    server = smtplib.SMTP(SMTP_SERVER, SMTP_PORT)
    server.starttls()
    server.login(SMTP_USER, SMTP_PASS)
    text = msg.as_string()
    server.sendmail(de, para, text)
    server.quit()
    print(f"Email enviado para {destinatario}")


if __name__ == '__main__':
    # '0.0.0.0' torna o servidor acessível na sua rede local
    app.run(debug=True, host='0.0.0.0', port=5000)