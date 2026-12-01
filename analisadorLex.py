import regex as re
from identificadores import *

# Instancia de la Clase Tokens() de identificadores y patron
tokens = Tokens()
familia_patron = tokens.familia_patron
reglas_lexicas = tokens.obtenerPatronMaestro()


def tokenizar(codigo, reglas_lexicas, familia_patron):
    # La funcion recorrera elemento uno por uno y generara la lista de tokkens
    tokens = []
    linea_actual = 1
    posicion = 0
    limite_codigo = len(codigo)
    # Compilación delas reglas lexicas
    patron = re.compile(reglas_lexicas)

    while posicion < limite_codigo:
        # Intenta hacer coincidir el patrón desde la posición actual
        coincidencia = patron.match(codigo, posicion)
        'print(coincidencia)'
        # Si ninguna regla coincide, se reporta un error de carácter 
        if not coincidencia:
            caracter_malo = codigo[posicion]
            mensaje_error = f"Error léxico: Carácter no permitido '{caracter_malo}' en la línea {linea_actual}."
            raise ValueError(mensaje_error)
        # Identifica la familia que hizo match y recupera el lexema
        familia = coincidencia.lastgroup
        lexema = coincidencia.group()
        # Avance del cursor al final de la coincidencia actual
        posicion = coincidencia.end()

        if familia == 'SALTO_LINEA':
            linea_actual += 1
            continue

        if familia == 'ESPACIO':
            continue

        if familia == 'DESCONOCIDO':
            mensaje_error = f"Error léxico: Carácter no permitido '{lexema}' en la línea {linea_actual}."
            raise ValueError(mensaje_error)

        tokens.append((familia, lexema, linea_actual))
    return tokens
    
def analizar_archivo(ruta_archivo, reglas_lexicas, familia_patron):
    # Funcion que realiza el llamado a la Tokenizacion y abre el archivo prueba 
    archivo = open(ruta_archivo, 'r', encoding='utf-8')
    codigo = archivo.read()
    archivo.close()

    resultado_tokens = tokenizar(codigo, reglas_lexicas, familia_patron)

    return resultado_tokens # Devuelve una lista con tokens

try:
    lista_de_tokens = analizar_archivo('prueba.txt',reglas_lexicas, familia_patron)
    print('\n')
    print('\n')

    # Recorre e imprime cada token extraído del archivo
    for token in lista_de_tokens:
        familia = token[0]
        lexema = token[1]
        linea = token[2]
         # Alinea el nombre de la familia a par que se vea bien
        familia_alineada = familia.ljust(15)
            
        print(str(linea) + '  ' + familia_alineada + "  " + repr(lexema))
    print('\n')
    print('\n')
    print('\n')

# Captura cualquier error léxico reportado por la función tokenizar
except ValueError as error:
    print(error)

