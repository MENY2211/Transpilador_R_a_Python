import sys
import regex as re
from analisadorLex import tokenizar, reglas_lexicas, familia_patron
from analisadorSin import Parser, ErrorSintactico


class ErrorEnLinea(ErrorSintactico):
    """Un error sintáctico que además sabe en qué línea ocurrió."""

    def __init__(self, linea, mensaje):
        ErrorSintactico.__init__(self, "Error sintáctico en la línea " + str(linea) + ": " + mensaje)
        self.linea = linea
        self.mensaje = mensaje


class ParserVerificador(Parser):
    # Es el mismo parser recursivo, pero en vez de detenerse en el primer
    # error lo anota por línea, se recupera y sigue con lo que viene.

    def __init__(self, tokens):
        Parser.__init__(self, tokens)
        self.errores = {}          # número de línea -> mensaje
        self.profundidad = 0       # qué tan anidado va el bloque actual
        self.n_bloques = 0         # cuántos bloques { } se han abierto
        self._pos_inicio = 0       # dónde empezó la sentencia actual
        self.lineas_con_tokens = set(t[2] for t in tokens)

    def error_en(self, token, mensaje):
        linea = token[2]
        # sentencia a medias al terminar el renglón ("y = i +"): el error es de ESE renglón
        if (self.pos < len(self.tokens) and token is self.tokens[self.pos]
                and self.pos > self._pos_inicio and self.pos > 0
                and self.tokens[self.pos - 1][2] < linea):
            linea = self.tokens[self.pos - 1][2]
        raise ErrorEnLinea(linea, mensaje)

    def error_fin_archivo(self, mensaje):
        raise ErrorEnLinea(self.linea_ultimo_token(), mensaje)

    def registrar_error(self, linea, mensaje, inicio=None):
        if linea not in self.errores:
            self.errores[linea] = mensaje
        # los renglones anteriores de la misma sentencia también quedan marcados
        if inicio is not None and inicio < linea:
            for n in range(inicio, linea):
                if n in self.lineas_con_tokens and n not in self.errores:
                    self.errores[n] = "la sentencia que empieza aquí tiene un error en la línea " + str(linea)

    def sentencia(self):
        self._pos_inicio = self.pos
        return Parser.sentencia(self)

    # Bloque { ... }: cada sentencia de adentro se verifica por separado
    def bloque(self):
        llave = self.esperar('LLAVE_IZQ', "'{' para abrir el bloque")
        self.n_bloques += 1
        self.profundidad += 1
        self.lista_sentencias(True)
        self.profundidad -= 1
        if self.actual() is None:
            self.registrar_error(llave[2], "falta cerrar con '}' el bloque que se abrió en esta línea")
        else:
            self.avanzar()

    def lista_sentencias(self, dentro_de_bloque):
        while self.actual() is not None:
            token = self.actual()
            if dentro_de_bloque and token[0] == 'LLAVE_DER':
                return
            inicio = token[2]
            pos_antes = self.pos
            bloques_antes = self.n_bloques
            self._pos_inicio = self.pos
            try:
                if token[0] == 'LLAVE_DER':
                    self.error_en(token, "llave '}' sin su '{' correspondiente")
                self.sentencia()
            except ErrorEnLinea as error:
                # si ya había abierto un bloque no se marcan todas sus líneas
                if self.n_bloques == bloques_antes:
                    self.registrar_error(error.linea, error.mensaje, inicio)
                else:
                    self.registrar_error(error.linea, error.mensaje)
                self.recuperar(error.linea)
                if self.pos == pos_antes and self.actual() is not None:
                    self.avanzar()  # nunca quedarse atorado en el mismo token
                self.bloque_de_recuperacion()

    def recuperar(self, linea_error):
        # Salta lo que queda del renglón con error; se detiene antes de una '{'
        # (para verificar el bloque que sigue) o de la '}' que cierra el bloque actual.
        while self.actual() is not None:
            token = self.actual()
            if token[2] > linea_error or token[0] == 'LLAVE_IZQ':
                break
            if token[0] == 'LLAVE_DER' and self.profundidad > 0:
                break
            self.avanzar()

    def bloque_de_recuperacion(self):
        # Si el encabezado de un for/if/function tenía error, el bloque que
        # viene después se verifica de todos modos, línea por línea.
        if self.familia_actual() != 'LLAVE_IZQ':
            return
        try:
            self.bloque()
        except ErrorEnLinea as error:
            self.registrar_error(error.linea, error.mensaje)
            return
        # Un else (o else if) que venga después también se verifica
        while self.familia_actual() == 'PR_ELSE':
            token_else = self.avanzar()
            siguiente = self.familia_actual()
            try:
                if siguiente == 'PR_IF':
                    self.sentencia_if()
                elif siguiente == 'LLAVE_IZQ':
                    self.bloque()
                else:
                    self.registrar_error(token_else[2], "después de else se esperaba '{' o un if")
                    break
            except ErrorEnLinea as error:
                self.registrar_error(error.linea, error.mensaje)
                self.recuperar(error.linea)
                break


def analizar_codigo(codigo):
    """Regresa {'lineas', 'errores': {linea: mensaje}, 'lexico': None o (linea, mensaje)}."""
    # Del final de cada renglón solo se quita UN '\r' (salto estilo Windows).
    piezas = codigo.split('\n')
    lineas = [t[:-1] if i < len(piezas) - 1 and t.endswith('\r') else t for i, t in enumerate(piezas)]

    # 1) análisis léxico, renglón por renglón (se detiene en el primer carácter inválido)
    tokens = []
    for numero, texto in enumerate(lineas, 1):
        try:
            for familia, lexema, _ in tokenizar(texto, reglas_lexicas, familia_patron):
                tokens.append((familia, lexema, numero))
        except ValueError as error:
            c = re.search(r"Carácter no permitido '(.+)' en", str(error))
            caracter = c.group(1) if c else '?'
            if caracter in ('"', "'"):
                mensaje = "comillas sin cerrar: el texto debe empezar y terminar en el mismo renglón"
            else:
                mensaje = "carácter no permitido " + repr(caracter)
            return {'lineas': lineas, 'errores': {}, 'lexico': (numero, mensaje)}

    # 2) análisis sintáctico con recuperación de errores
    parser = ParserVerificador(tokens)
    parser.lista_sentencias(False)
    return {'lineas': lineas, 'errores': parser.errores, 'lexico': None}


def imprimir_reporte(resultado):
    lineas, errores, lexico = resultado['lineas'], resultado['errores'], resultado['lexico']
    print('\nVERIFICACIÓN LÍNEA POR LÍNEA\n')

    if lexico is not None:   # error léxico: el análisis se detiene
        for numero, texto in enumerate(lineas[:lexico[0]], 1):
            if texto.strip() == '':
                continue
            estado = '[ERROR]' if numero == lexico[0] else '[lex OK]'
            print('Línea ' + str(numero).rjust(3) + '  ' + estado.ljust(9) + ' ' + texto.rstrip())
        print(' ' * 21 + '-> Error léxico: ' + lexico[1])
        print('\nEl análisis se detuvo en la línea ' + str(lexico[0]) + ' por un error léxico.\n')
        return

    total_codigo = total_error = 0
    for numero, texto in enumerate(lineas, 1):
        if texto.strip() == '':
            continue
        mal = numero in errores
        total_error += mal
        total_codigo += not texto.strip().startswith('#')
        print('Línea ' + str(numero).rjust(3) + '  ' + ('[ERROR]' if mal else '[OK]').ljust(9) + ' ' + texto.rstrip())
        if mal:
            print(' ' * 21 + '-> ' + ('Error sintáctico' if errores[numero].startswith('se esperaba') else errores[numero]))

    if total_error == 0:
        print('\nRESULTADO: correcto. ' + str(total_codigo) + ' líneas de código verificadas, sin errores.\n')
    else:
        print('\nRESULTADO: ' + str(total_error) + ' línea(s) con error de ' + str(total_codigo) + ' líneas de código.\n')


if __name__ == '__main__':
    ruta = sys.argv[1] if len(sys.argv) > 1 else 'prueba.txt'
    try:
        with open(ruta, 'r', encoding='utf-8') as archivo:
            codigo = archivo.read()
    except FileNotFoundError:
        print("No se encontró el archivo '" + ruta + "'")
        sys.exit(1)
    imprimir_reporte(analizar_codigo(codigo))