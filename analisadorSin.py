import sys
import io
import contextlib
import regex as re
from analisadorLex import analizar_archivo, tokenizar, reglas_lexicas, familia_patron

# Se lanza cuando los tokens no respetan la gramática
class ErrorSintactico(Exception):
    pass


def tipo_de_nodo(nodo):
    # Tipo de una expresión: 'double', 'string' o None (no se sabe)
    if nodo.tipo == 'Double':
        return 'double'
    if nodo.tipo == 'String':
        return 'string'
    if nodo.tipo == 'Length':
        return 'double'
    if nodo.tipo == 'Negativo' or nodo.tipo == 'Agrupacion':
        return tipo_de_nodo(nodo.hijos[0])
    if nodo.tipo == 'Operacion':
        # double (+ - * /) double = double
        if tipo_de_nodo(nodo.hijos[0]) == 'double' and tipo_de_nodo(nodo.hijos[1]) == 'double':
            return 'double'
        return None
    if nodo.tipo == 'Contenedor':
        for hijo in nodo.hijos:
            tipo = tipo_de_nodo(hijo)
            if tipo is not None:
                return tipo
        return None
    return None


def revisar_tipos_contenedor(elementos):
    # Regla: un c() es de un solo tipo; regresa (línea, mensaje) si mezcla
    tipo_base = None
    for elemento in elementos:
        tipo = tipo_de_nodo(elemento)
        if tipo is None:
            continue
        if tipo_base is None:
            tipo_base = tipo
        elif tipo != tipo_base:
            return (elemento.linea,
                    "un contenedor c() solo admite un tipo de dato, pero mezcla " +
                    tipo_base + " con " + tipo)
    return None


def contar_comparaciones(nodo):
    # Cuántas comparaciones (==, <, ...) hay dentro de una condición
    if nodo.tipo == 'Comparacion':
        return 1
    return sum(contar_comparaciones(hijo) for hijo in nodo.hijos)


# Nodo del árbol: tipo, valor opcional e hijos
class Nodo:

    def __init__(self, tipo, valor=None, hijos=None, linea=None):
        self.tipo = tipo
        self.valor = valor
        self.hijos = hijos if hijos is not None else []
        self.linea = linea

    def mostrar(self, nivel=0):
        # 4 espacios de sangría por nivel
        sangria = "    " * nivel
        if self.valor is not None:
            texto = sangria + self.tipo + ": " + str(self.valor)
        else:
            texto = sangria + self.tipo
        lineas = [texto]
        for hijo in self.hijos:
            lineas.append(hijo.mostrar(nivel + 1))
        return "\n".join(lineas)


class Parser:
    COMPARADORES = ('SB_IGUALDAD', 'SB_DIFERENTE', 'SB_MENOR_QUE',
                    'SB_MAYOR_QUE', 'SB_MENOR_IGUAL', 'SB_MAYOR_IGUAL')

    # Regla: las funciones aceptan de 0 a 2 argumentos
    MAX_ARGUMENTOS_FUNCION = 2

    # Regla: un if solo puede tener 2 comparaciones
    MAX_COMPARACIONES_IF = 2

    def __init__(self, tokens):
        # Los comentarios no le sirven al parser
        self.tokens = [t for t in tokens if t[0] != 'COMENTARIO']
        self.pos = 0                # token que se está revisando
        self.inicio_sentencia = 0   # dónde empezó la sentencia actual

    # --- Manejo de tokens ---
    def actual(self):
        # Token actual, o None si ya no hay
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def familia_actual(self):
        token = self.actual()
        if token is None:
            return 'EOF'  # fin del archivo
        return token[0]

    def avanzar(self):
        # Consume y regresa el token actual
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def linea_ultimo_token(self):
        if len(self.tokens) == 0:
            return 1
        return self.tokens[-1][2]

    def error_en(self, token, mensaje):
        # Lanza el error con su número de línea
        linea = token[2]
        # Sentencia incompleta ("y = x +"): el error es del renglón donde quedó
        if (self.pos < len(self.tokens) and token is self.tokens[self.pos]
                and self.pos > self.inicio_sentencia
                and self.tokens[self.pos - 1][2] < linea):
            linea = self.tokens[self.pos - 1][2]
        raise ErrorSintactico("Error sintáctico en la línea " + str(linea) + ": " + mensaje)

    def error_fin_archivo(self, mensaje):
        raise ErrorSintactico(
            "Error sintáctico en la línea " + str(self.linea_ultimo_token()) + ": " + mensaje)

    def esperar(self, familia, descripcion):
        # Exige un token de esa familia; si no, error
        token = self.actual()
        if token is None:
            self.error_fin_archivo("se esperaba " + descripcion + " pero se llegó al final del archivo")
        if token[0] != familia:
            self.error_en(token, "se esperaba " + descripcion + " pero se encontró '" + token[1] + "'")
        return self.avanzar()

    def verificar_fin_de_sentencia(self):
        # Regla: cada sentencia en su propia línea (la '}' sí puede ir pegada)
        siguiente = self.actual()
        if siguiente is None or siguiente[0] == 'LLAVE_DER':
            return
        if siguiente[0] in self.COMPARADORES or siguiente[0] in ('OP_AND', 'OP_OR'):
            self.error_en(siguiente, "las comparaciones y los operadores lógicos (&&, ||) solo se pueden "
                                     "usar dentro de un if (se encontró '" + siguiente[1] + "')")
        if siguiente[2] == self.tokens[self.pos - 1][2]:
            self.error_en(siguiente, "cada sentencia debe ir en su propia línea "
                                     "(se encontró '" + siguiente[1] + "' pegado a la sentencia anterior)")

    def misma_linea_que_anterior(self):
        # Evita que un '-3' en renglón nuevo se pegue a la línea anterior
        return self.actual()[2] == self.tokens[self.pos - 1][2]

    # --- Programa y sentencias ---
    def programa(self):
        sentencias = []
        while self.actual() is not None:
            sentencias.append(self.sentencia())
        return Nodo('Programa', hijos=sentencias)

    def sentencia(self):
        # Elige la regla según la primera palabra
        self.inicio_sentencia = self.pos
        familia = self.familia_actual()
        token = self.actual()

        if familia == 'PR_IF':
            nodo = self.sentencia_if()
        elif familia == 'PR_FOR':
            nodo = self.sentencia_for()
        elif familia == 'PR_PRINT':
            nodo = self.sentencia_print()
        elif familia == 'PR_RETURN':
            nodo = self.sentencia_return()
        elif familia == 'VARIABLE':
            nodo = self.asignacion()
        elif familia == 'FUNCION':
            # toda función devuelve un valor: la llamada se guarda en una variable
            self.error_en(token, "la llamada a una función debe guardarse en una variable "
                                 "(x = " + token[1] + "(...))")
        elif familia == 'PR_FUNCTION':
            nodo = self.definicion_funcion()
        elif familia == 'CONTENEDOR':
            # contenedor suelto:  c(3, 34, 4)
            nodo = self.factor()
        elif familia == 'PR_ELSE':
            self.error_en(token, "'else' sin un 'if' anterior")
        elif familia == 'LLAVE_DER':
            self.error_en(token, "llave '}' sin su '{' correspondiente")
        else:
            self.error_en(token, "se esperaba el inicio de una sentencia (variable, if, for, print, "
                                 "return o función) pero se encontró '" + token[1] + "'")

        self.verificar_fin_de_sentencia()
        return nodo

    def bloque(self):
        # { sentencias }
        llave = self.esperar('LLAVE_IZQ', "'{' para abrir el bloque")
        sentencias = []
        while self.familia_actual() != 'LLAVE_DER':
            if self.actual() is None:
                self.error_fin_archivo("falta cerrar con '}' el bloque que se abrió en la línea " + str(llave[2]))
            sentencias.append(self.sentencia())
        cierre = self.esperar('LLAVE_DER', "'}'")
        nodo = Nodo('Bloque', hijos=sentencias, linea=llave[2])
        nodo.fin = cierre[2]      # línea del '}' (la usa el semántico)
        return nodo

    # --- Asignación ---
    def asignacion(self):
        variable = self.esperar('VARIABLE', "el nombre de una variable")
        destino = Nodo('Variable', variable[1], linea=variable[2])

        # Posición de un contenedor:  v[2] = 5
        if self.familia_actual() == 'CORCHETE_IZQ':
            self.avanzar()
            indice = self.expresion()
            self.esperar('CORCHETE_DER', "']'")
            destino = Nodo('Indice', hijos=[destino, indice], linea=variable[2])

        self.esperar('SB_ASIGNACION', "'=' (la asignación solo usa '=')")

        # Lado derecho: una función o una expresión
        if self.familia_actual() == 'PR_FUNCTION':
            valor = self.definicion_funcion()
        else:
            valor = self.expresion()

        return Nodo('Asignacion', hijos=[destino, valor], linea=variable[2])

    # --- if / else ---
    def sentencia_if(self):
        token_if = self.esperar('PR_IF', "'if'")
        self.esperar('PARENTESIS_IZQ', "'(' después de if")
        condicion = self.condicion()
        if contar_comparaciones(condicion) > self.MAX_COMPARACIONES_IF:
            self.error_en(token_if, "un if solo puede tener " + str(self.MAX_COMPARACIONES_IF) +
                                    " comparaciones")
        self.esperar('PARENTESIS_DER', "')' para cerrar la condición del if")
        entonces = self.bloque()
        hijos = [condicion, entonces]

        if self.familia_actual() == 'PR_ELSE':
            self.avanzar()
            if self.familia_actual() == 'PR_IF':
                # else if = un else que contiene otro if
                hijos.append(Nodo('Else', hijos=[self.sentencia_if()]))
            else:
                hijos.append(Nodo('Else', hijos=[self.bloque()]))

        return Nodo('If', hijos=hijos, linea=token_if[2])

    def condicion(self):
        # Une comparaciones con || (menor prioridad) y && (mayor)
        nodo = self.condicion_and()
        while self.familia_actual() == 'OP_OR':
            operador = self.avanzar()
            derecha = self.condicion_and()
            nodo = Nodo('Logico', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def condicion_and(self):
        # comparaciones unidas con &&
        nodo = self.comparacion()
        while self.familia_actual() == 'OP_AND':
            operador = self.avanzar()
            derecha = self.comparacion()
            nodo = Nodo('Logico', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def comparacion(self):
        # Una comparación:  expresion COMPARADOR expresion  (o una condición entre paréntesis)
        if self.familia_actual() == 'PARENTESIS_IZQ':
            inicio = self.pos
            try:
                self.avanzar()
                nodo = self.condicion()
                self.esperar('PARENTESIS_DER', "')'")
                return nodo
            except ErrorSintactico:
                self.pos = inicio      # no era una condición: es una expresión como (a + 1) > 2
        izquierda = self.expresion()

        token = self.actual()
        if token is None:
            self.error_fin_archivo("se esperaba un operador de comparación pero se llegó al final del archivo")
        if token[0] not in self.COMPARADORES:
            self.error_en(token, "se esperaba un operador de comparación (==, !=, <, >, <=, >=) "
                                 "pero se encontró '" + token[1] + "'")
        operador = self.avanzar()
        derecha = self.expresion()

        if self.familia_actual() in self.COMPARADORES:
            self.error_en(self.actual(), "no se pueden encadenar comparaciones (se encontró otra: '" +
                                         self.actual()[1] + "'); únelas con && o ||")

        return Nodo('Comparacion', operador[1], hijos=[izquierda, derecha], linea=operador[2])

    # --- for ---
    def sentencia_for(self):
        token_for = self.esperar('PR_FOR', "'for'")
        self.esperar('PARENTESIS_IZQ', "'(' después de for")
        variable = self.esperar('VARIABLE', "la variable del for")
        self.esperar('PR_IN', "'in' después de la variable del for")
        rango = self.rango()
        self.esperar('PARENTESIS_DER', "')' para cerrar el for")
        cuerpo = self.bloque()
        return Nodo('For', hijos=[Nodo('Variable', variable[1], linea=variable[2]), rango, cuerpo],
                    linea=token_for[2])

    def rango(self):
        # Un rango (1:10) o una expresión (v, c(1,2,3)...)
        inicio = self.expresion()
        if self.familia_actual() == 'OP_DOS_PUNTOS':
            dos_puntos = self.avanzar()
            fin = self.expresion()
            return Nodo('Rango', hijos=[inicio, fin], linea=dos_puntos[2])
        return inicio

    # --- print y return ---
    def sentencia_print(self):
        token = self.esperar('PR_PRINT', "'print'")
        self.esperar('PARENTESIS_IZQ', "'(' después de print")
        valor = self.expresion()
        if self.familia_actual() == 'SEPARADOR':      # como en R, print no imprime varios valores
            self.error_en(self.actual(), "'print' solo acepta 1 argumento")
        self.esperar('PARENTESIS_DER', "')' para cerrar print")
        return Nodo('Print', hijos=[valor], linea=token[2])

    def sentencia_return(self):
        token = self.esperar('PR_RETURN', "'return'")
        self.esperar('PARENTESIS_IZQ', "'(' después de return")
        valor = self.expresion()
        self.esperar('PARENTESIS_DER', "')' para cerrar return")
        return Nodo('Return', hijos=[valor], linea=token[2])

    # --- Funciones ---
    def definicion_funcion(self):
        token = self.esperar('PR_FUNCTION', "'function'")
        self.esperar('PARENTESIS_IZQ', "'(' después de function")

        parametros = []
        if self.familia_actual() != 'PARENTESIS_DER':
            while True:
                parametro = self.esperar('VARIABLE', "el nombre de un parámetro")
                parametros.append(Nodo('Parametro', parametro[1], linea=parametro[2]))
                if len(parametros) > self.MAX_ARGUMENTOS_FUNCION:
                    self.error_en(parametro, "una función solo puede tener de 0 a " +
                                             str(self.MAX_ARGUMENTOS_FUNCION) + " argumentos")
                if self.familia_actual() == 'SEPARADOR':
                    self.avanzar()
                else:
                    break

        self.esperar('PARENTESIS_DER', "')' para cerrar los parámetros de la función")
        cuerpo = self.bloque()
        # Regla: toda función termina con un return
        if not cuerpo.hijos or cuerpo.hijos[-1].tipo != 'Return':
            self.error_en(('LLAVE_DER', '}', cuerpo.fin), "toda función debe terminar con un return(...)")
        return Nodo('Funcion', hijos=[Nodo('Parametros', hijos=parametros), cuerpo], linea=token[2])

    def argumentos(self, maximo, nombre):
        # Lee '(' expr, expr ')' ; 'maximo' = argumentos permitidos (None = sin límite)
        self.esperar('PARENTESIS_IZQ', "'(' después de " + nombre)
        lista = []
        if self.familia_actual() != 'PARENTESIS_DER':
            while True:
                inicio_argumento = self.actual()
                lista.append(self.expresion())
                if maximo is not None and len(lista) > maximo:
                    self.error_en(inicio_argumento, "'" + nombre + "' solo acepta de 0 a " +
                                                    str(maximo) + " argumentos")
                if self.familia_actual() == 'SEPARADOR':
                    self.avanzar()
                else:
                    break
        self.esperar('PARENTESIS_DER', "')' para cerrar los argumentos de " + nombre)
        return lista

    def llamada_funcion(self):
        token = self.esperar('FUNCION', "el nombre de una función")
        lista = self.argumentos(self.MAX_ARGUMENTOS_FUNCION, token[1])
        return Nodo('Llamada', token[1], hijos=lista, linea=token[2])

    # --- Expresiones (el orden define la precedencia) ---
    def expresion(self):
        # suma y resta (menor prioridad)
        nodo = self.termino()
        while self.familia_actual() in ('OP_SUMA', 'OP_RESTA') and self.misma_linea_que_anterior():
            operador = self.avanzar()
            derecha = self.termino()
            nodo = Nodo('Operacion', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def termino(self):
        # * y / (mayor prioridad)
        nodo = self.factor()
        while self.familia_actual() in ('OP_MULT', 'OP_DIV') and self.misma_linea_que_anterior():
            operador = self.avanzar()
            derecha = self.factor()
            nodo = Nodo('Operacion', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def factor(self):
        # Piezas básicas: número, texto, variable, ( ), -x, c(), length, llamada
        familia = self.familia_actual()
        token = self.actual()

        if familia == 'DOUBLE':
            self.avanzar()
            return Nodo('Double', token[1], linea=token[2])

        if familia == 'STRING':
            self.avanzar()
            return Nodo('String', token[1], linea=token[2])

        if familia == 'VARIABLE':
            self.avanzar()
            nodo = Nodo('Variable', token[1], linea=token[2])
            if self.familia_actual() == 'CORCHETE_IZQ':
                self.avanzar()
                indice = self.expresion()
                self.esperar('CORCHETE_DER', "']'")
                nodo = Nodo('Indice', hijos=[nodo, indice], linea=token[2])
            return nodo

        if familia == 'PARENTESIS_IZQ':
            self.avanzar()
            interior = self.expresion()
            self.esperar('PARENTESIS_DER', "')' para cerrar el paréntesis")
            return Nodo('Agrupacion', hijos=[interior], linea=token[2])

        if familia == 'OP_RESTA':
            # signo negativo
            self.avanzar()
            operando = self.factor()
            return Nodo('Negativo', hijos=[operando], linea=token[2])

        if familia == 'CONTENEDOR':
            self.avanzar()
            lista = self.argumentos(None, 'c')
            # Regla: c() de un solo tipo
            problema = revisar_tipos_contenedor(lista)
            if problema is not None:
                self.error_en(('CONTENEDOR', 'c', problema[0]), problema[1])
            return Nodo('Contenedor', hijos=lista, linea=token[2])

        if familia == 'PR_LENGTH':
            self.avanzar()
            lista = self.argumentos(None, 'length')
            if len(lista) != 1:
                self.error_en(token, "'length' necesita exactamente 1 argumento")
            return Nodo('Length', hijos=lista, linea=token[2])

        if familia == 'FUNCION':
            return self.llamada_funcion()

        if token is None:
            self.error_fin_archivo("se esperaba un valor (número, texto, variable o llamada) pero se llegó al final del archivo")
        self.error_en(token, "se esperaba un valor (número, texto, variable o llamada) "
                             "pero se encontró '" + token[1] + "'")


# Recibe los tokens y regresa el árbol sintáctico
def analizar_sintaxis(tokens):
    parser = Parser(tokens)
    return parser.programa()


def linea_lexica(codigo):
    # Línea donde falla el léxico (prueba renglón por renglón)
    for numero, texto in enumerate(codigo.split('\n'), 1):
        try:
            with contextlib.redirect_stdout(io.StringIO()):   # silencia al lexer
                tokenizar(texto.rstrip('\r'), reglas_lexicas, familia_patron)
        except ValueError:
            return numero
    return None


def imprimir_lineas(codigo, error=None, linea_error=None):
    # Sin error: Línea N [OK] texto ; con error: solo muestra la línea fallida
    lineas = codigo.split('\n')
    if error is not None and linea_error is None:
        coincidencia = re.search(r"línea (\d+)", str(error))
        linea_error = int(coincidencia.group(1)) if coincidencia else len(lineas)

    if error is not None:
        # con error solo se muestra la línea fallida (las anteriores no se marcan [OK])
        texto = lineas[linea_error - 1].rstrip('\r').rstrip() if 0 < linea_error <= len(lineas) else ''
        mensaje = str(error)
        etapa = 'LÉXICO' if mensaje.startswith('Error léxico') else 'SINTÁCTICO'
        if mensaje.startswith('Error sintáctico'):
            mensaje = mensaje.split(': ', 1)[1]
            # los "se esperaba..." salen solo como "Error sintáctico"
            mensaje = 'Error sintáctico' if mensaje.startswith('se esperaba') else mensaje
        print('\nERROR ' + etapa + ' EN LA LÍNEA ' + str(linea_error) + '\n')
        print('  ' + str(linea_error).rjust(3) + ' | ' + texto)
        print('        -> ' + mensaje)
        print('\nEl análisis se detuvo en la etapa ' + ('léxica' if etapa == 'LÉXICO' else 'sintáctica') + '. Corrige este error para continuar con las siguientes etapas.\n')
        return

    print('\nVERIFICACIÓN LÍNEA POR LÍNEA\n')
    total = 0
    for numero, texto in enumerate(lineas, 1):
        texto = texto.rstrip('\r').rstrip()
        if texto.strip() == '':
            continue
        total += not texto.strip().startswith('#')
        print('Línea ' + str(numero).rjust(3) + '  ' + '[OK]'.ljust(9) + ' ' + texto)
    print('\nRESULTADO: correcto. ' + str(total) + ' líneas de código verificadas, sin errores.\n')


# Uso:  python analisadorSin.py archivo.txt [--arbol]   (sin archivo usa prueba.txt)
if __name__ == '__main__':
    argumentos = [a for a in sys.argv[1:] if not a.startswith('--')]
    ruta = argumentos[0] if argumentos else 'prueba.txt'

    try:
        with open(ruta, 'r', encoding='utf-8') as archivo:
            codigo = archivo.read().replace('\r\n', '\n')
    except FileNotFoundError:
        print("No se encontró el archivo '" + ruta + "'")
        sys.exit(1)

    try:
        arbol = analizar_sintaxis(tokenizar(codigo, reglas_lexicas, familia_patron))
        if '--arbol' in sys.argv:
            print('\nAnálisis sintáctico exitoso. Árbol sintáctico:\n')
            print(arbol.mostrar())
            print('')
        else:
            imprimir_lineas(codigo)
    except ValueError as error:                      # error léxico
        imprimir_lineas(codigo, error, linea_lexica(codigo))
    except ErrorSintactico as error:
        imprimir_lineas(codigo, error)
