import sys
from analisadorLex import analizar_archivo, tokenizar, reglas_lexicas, familia_patron

class ErrorSintactico(Exception):
    """Error que se lanza cuando los tokens no respetan la gramática."""
    pass


def tipo_de_nodo(nodo):
    # Regresa el tipo de dato de una expresión: 'double', 'string', o None
    if nodo.tipo == 'Double':
        return 'double'
    if nodo.tipo == 'String':
        return 'string'
    if nodo.tipo == 'Length':
        return 'double'
    if nodo.tipo == 'Negativo' or nodo.tipo == 'Agrupacion':
        return tipo_de_nodo(nodo.hijos[0])
    if nodo.tipo == 'Operacion':
        # una operación entre dos doubles da un double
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
    # Regla: un contenedor c() es de UN solo tipo (todo double o todo string).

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


class Nodo:
    """Un nodo del árbol sintáctico: un tipo, un valor opcional y sus hijos."""

    def __init__(self, tipo, valor=None, hijos=None, linea=None):
        self.tipo = tipo
        self.valor = valor
        self.hijos = hijos if hijos is not None else []
        self.linea = linea

    def mostrar(self, nivel=0):
        # Cada nivel del árbol se imprime con 4 espacios más de sangría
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

    # Regla del profesor: las funciones aceptan de 0 a 2 argumentos
    MAX_ARGUMENTOS_FUNCION = 2

    def __init__(self, tokens):
        # El lexer deja los COMENTARIO como tokens; al parser no le sirven,
        # así que los quitamos antes de empezar.
        self.tokens = [t for t in tokens if t[0] != 'COMENTARIO']
        self.pos = 0  # posición del token que estamos revisando

    # ----------------------------------------------------------
    # Herramientas básicas para moverse por la lista de tokens
    # ----------------------------------------------------------
    def actual(self):
        # Regresa el token actual, o None si ya no quedan tokens
        if self.pos < len(self.tokens):
            return self.tokens[self.pos]
        return None

    def familia_actual(self):
        token = self.actual()
        if token is None:
            return 'EOF'  # EOF = End Of File (fin del archivo)
        return token[0]

    def avanzar(self):
        # Consume el token actual y lo regresa
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def linea_ultimo_token(self):
        if len(self.tokens) == 0:
            return 1
        return self.tokens[-1][2]

    def error_en(self, token, mensaje):
        raise ErrorSintactico(
            "Error sintáctico en la línea " + str(token[2]) + ": " + mensaje)

    def error_fin_archivo(self, mensaje):
        raise ErrorSintactico(
            "Error sintáctico en la línea " + str(self.linea_ultimo_token()) + ": " + mensaje)

    def esperar(self, familia, descripcion):
        # Exige que el token actual sea de cierta familia; si no, error.
        token = self.actual()
        if token is None:
            self.error_fin_archivo("se esperaba " + descripcion + " pero se llegó al final del archivo")
        if token[0] != familia:
            self.error_en(token, "se esperaba " + descripcion + " pero se encontró '" + token[1] + "'")
        return self.avanzar()

    def verificar_fin_de_sentencia(self):
        # Una sentencia termina cuando la siguiente palabra ya no puede seguir
        # a la expresión. No importa si está en el mismo renglón o en otro:
        # todo el programa puede ir en UNA sola línea, por ejemplo:
        #     x = 1 y = 2 for(i in 1:3){ print(i) }
        # Lo único que se vigila aquí es una comparación fuera de un if.
        siguiente = self.actual()
        if siguiente is None or siguiente[0] == 'LLAVE_DER':
            return
        if siguiente[0] in self.COMPARADORES or siguiente[0] in ('OP_AND', 'OP_OR'):
            self.error_en(siguiente, "las comparaciones y los operadores lógicos (&&, ||) solo se pueden "
                                     "usar dentro de un if (se encontró '" + siguiente[1] + "')")

    def misma_linea_que_anterior(self):
        # Sirve para que un operador al INICIO de un renglón nuevo no se
        # "pegue" a la expresión del renglón anterior:
        #     x = 5
        #     -3        <- esto NO es 5 - 3, es una sentencia nueva (y errónea)
        return self.actual()[2] == self.tokens[self.pos - 1][2]

    # ----------------------------------------------------------
    # programa y sentencias
    # ----------------------------------------------------------
    def programa(self):
        sentencias = []
        while self.actual() is not None:
            sentencias.append(self.sentencia())
        return Nodo('Programa', hijos=sentencias)

    def sentencia(self):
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
            nodo = self.llamada_funcion()
        elif familia == 'PR_FUNCTION':
            nodo = self.definicion_funcion()
        elif familia == 'CONTENEDOR':
            # un contenedor suelto en su propio renglón:  c(3, 34, 4)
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
        llave = self.esperar('LLAVE_IZQ', "'{' para abrir el bloque")
        sentencias = []
        while self.familia_actual() != 'LLAVE_DER':
            if self.actual() is None:
                self.error_fin_archivo("falta cerrar con '}' el bloque que se abrió en la línea " + str(llave[2]))
            sentencias.append(self.sentencia())
        self.esperar('LLAVE_DER', "'}'")
        return Nodo('Bloque', hijos=sentencias, linea=llave[2])

    # ----------------------------------------------------------
    # asignación
    # ----------------------------------------------------------
    def asignacion(self):
        variable = self.esperar('VARIABLE', "el nombre de una variable")
        destino = Nodo('Variable', variable[1], linea=variable[2])

        # Asignar a una posición de un contenedor:  v[2] = 5
        if self.familia_actual() == 'CORCHETE_IZQ':
            self.avanzar()
            indice = self.expresion()
            self.esperar('CORCHETE_DER', "']'")
            destino = Nodo('Indice', hijos=[destino, indice], linea=variable[2])

        self.esperar('SB_ASIGNACION', "'=' (la asignación solo usa '=')")

        # El lado derecho puede ser una función nueva o una expresión normal
        if self.familia_actual() == 'PR_FUNCTION':
            valor = self.definicion_funcion()
        else:
            valor = self.expresion()

        return Nodo('Asignacion', hijos=[destino, valor], linea=variable[2])

    # ----------------------------------------------------------
    # if / else
    # ----------------------------------------------------------
    def sentencia_if(self):
        token_if = self.esperar('PR_IF', "'if'")
        self.esperar('PARENTESIS_IZQ', "'(' después de if")
        condicion = self.condicion()
        self.esperar('PARENTESIS_DER', "')' para cerrar la condición del if")
        entonces = self.bloque()
        hijos = [condicion, entonces]

        if self.familia_actual() == 'PR_ELSE':
            self.avanzar()
            if self.familia_actual() == 'PR_IF':
                # else if: se trata como un 'else' que contiene otro if
                hijos.append(Nodo('Else', hijos=[self.sentencia_if()]))
            else:
                hijos.append(Nodo('Else', hijos=[self.bloque()]))

        return Nodo('If', hijos=hijos, linea=token_if[2])

    def condicion(self):
        # La condición del if une comparaciones con || (menor prioridad) y && (mayor):
        #     a < 1 && b > 2 || c == 3     se lee como     (a < 1 && b > 2) || (c == 3)
        nodo = self.condicion_and()
        while self.familia_actual() == 'OP_OR':
            operador = self.avanzar()
            derecha = self.condicion_and()
            nodo = Nodo('Logico', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def condicion_and(self):
        nodo = self.comparacion()
        while self.familia_actual() == 'OP_AND':
            operador = self.avanzar()
            derecha = self.comparacion()
            nodo = Nodo('Logico', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def comparacion(self):
        # UNA comparación:  expresion  COMPARADOR  expresion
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

    # ----------------------------------------------------------
    # for
    # ----------------------------------------------------------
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
        # Acepta un rango (1:10) o cualquier expresión (v, c(1,2,3), length(v)...)
        inicio = self.expresion()
        if self.familia_actual() == 'OP_DOS_PUNTOS':
            dos_puntos = self.avanzar()
            fin = self.expresion()
            return Nodo('Rango', hijos=[inicio, fin], linea=dos_puntos[2])
        return inicio

    # ----------------------------------------------------------
    # print y return
    # ----------------------------------------------------------
    def sentencia_print(self):
        token = self.esperar('PR_PRINT', "'print'")
        self.esperar('PARENTESIS_IZQ', "'(' después de print")
        valor = self.expresion()
        self.esperar('PARENTESIS_DER', "')' para cerrar print")
        return Nodo('Print', hijos=[valor], linea=token[2])

    def sentencia_return(self):
        token = self.esperar('PR_RETURN', "'return'")
        self.esperar('PARENTESIS_IZQ', "'(' después de return")
        valor = self.expresion()
        self.esperar('PARENTESIS_DER', "')' para cerrar return")
        return Nodo('Return', hijos=[valor], linea=token[2])

    # ----------------------------------------------------------
    # funciones
    # ----------------------------------------------------------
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
        return Nodo('Funcion', hijos=[Nodo('Parametros', hijos=parametros), cuerpo], linea=token[2])

    def argumentos(self, maximo, nombre):
        # Lee '(' expresion, expresion ... ')'  y regresa la lista de expresiones.
        # 'maximo' es cuántos argumentos se permiten (None = sin límite).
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

    # ----------------------------------------------------------
    # expresiones (el orden de estas 3 funciones define la precedencia)
    # ----------------------------------------------------------
    def expresion(self):
        # suma y resta (la menor prioridad)
        nodo = self.termino()
        while self.familia_actual() in ('OP_SUMA', 'OP_RESTA') and self.misma_linea_que_anterior():
            operador = self.avanzar()
            derecha = self.termino()
            nodo = Nodo('Operacion', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def termino(self):
        # multiplicación y división (mayor prioridad que suma y resta)
        nodo = self.factor()
        while self.familia_actual() in ('OP_MULT', 'OP_DIV') and self.misma_linea_que_anterior():
            operador = self.avanzar()
            derecha = self.factor()
            nodo = Nodo('Operacion', operador[1], hijos=[nodo, derecha], linea=operador[2])
        return nodo

    def factor(self):
        # Las piezas más pequeñas de una expresión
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
            # Número negativo (ya no es tarea del lexer decidir si '-' es resta o signo)
            self.avanzar()
            operando = self.factor()
            return Nodo('Negativo', hijos=[operando], linea=token[2])

        if familia == 'CONTENEDOR':
            self.avanzar()
            lista = self.argumentos(None, 'c')
            # Regla: el contenedor es de un solo tipo (double o string)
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


def analizar_sintaxis(tokens):
    parser = Parser(tokens)
    return parser.programa()


# ------------------------------------------------------------
# Punto de entrada:  python analisadorSintactico.py [archivo.txt]
# Si no le das archivo, usa prueba.txt
# ------------------------------------------------------------
if __name__ == '__main__':
    ruta = 'prueba.txt'
    if len(sys.argv) > 1:
        ruta = sys.argv[1]

    try:
        lista_de_tokens = analizar_archivo(ruta, reglas_lexicas, familia_patron)
        arbol = analizar_sintaxis(lista_de_tokens)
        print('\nAnálisis sintáctico exitoso. Árbol sintáctico:\n')
        print(arbol.mostrar())
        print('')

    except FileNotFoundError:
        print("No se encontró el archivo '" + ruta + "'")
    except ValueError as error:
        # Error léxico (carácter no permitido)
        print(error)
    except ErrorSintactico as error:
        print(error)