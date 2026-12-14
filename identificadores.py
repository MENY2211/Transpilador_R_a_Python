class Tokens:
    def __init__(self):
        self.familia_patron = [
            # Comentario de una Linea
            ('COMENTARIO', r'#.*'),
            # Acepta los dos tipos de strings (comillas dobles o simples)
            # El ?: es un grupo que NO captura
            # El \n dentro de [^...] evita que un string cruce renglones
            ('STRING', r'(?:"[^"\\\n]*(?:\\.[^"\\\n]*)*"|\'[^\'\\\n]*(?:\\.[^\'\\\n]*)*\')'),
            ('DOUBLE', r'\d+(?:\.\d+)?'),
            # Operadores lógicos de R:  &&  (y)   ||  (o)   y también & y | (versión de un solo símbolo)
            # Van ANTES de los símbolos sueltos para que '&' y '|' no se lean como un carácter desconocido
            ('OP_AND', r'&&|&'),
            ('OP_OR', r'\|\||\|'),
            # Palabras reservadas
            # El \b es el limite de palabras
            ('PR_IF', r'\bif(?![\w.])'),
            ('PR_ELSE', r'\belse(?![\w.])'),
            ('PR_FOR', r'\bfor(?![\w.])'),
            ('PR_IN', r'\bin(?![\w.])'),
            ('PR_RETURN', r'\breturn(?![\w.])'),
            ('PR_FUNCTION', r'\bfunction(?![\w.])'),
            ('PR_PRINT', r'\bprint(?=[ \t]*\()'),
            ('PR_LENGTH', r'\blength(?=[ \t]*\()'),
            # Contenedor y funciones
            # El ?= comprueba si el patrón está justo después de la posición actual
            ('CONTENEDOR', r'\bc(?=[ \t]*\()'),
            ('FUNCION', r'[a-zA-Z_][\w.]*(?=[ \t]*\()'),
            # Variable
            ('VARIABLE', r'[a-zA-Z_][a-z_A-Z.0-9]*'),
            # Simbolos
            ('SB_MENOR_IGUAL', r'<='),
            ('SB_MAYOR_IGUAL', r'>='),
            ('SB_IGUALDAD', r'=='),
            ('SB_DIFERENTE', r'!='),
            ('SB_MENOR_QUE', r'<'),
            ('SB_MAYOR_QUE', r'>'),
            ('SB_ASIGNACION', r'='),
            # Operaciones
            ('OP_SUMA', r'\+'),
            ('OP_RESTA', r'-'),
            ('OP_MULT', r'\*'),
            ('OP_DIV', r'/'),
            ('OP_DOS_PUNTOS', r':'),
            # Llaves
            ('PARENTESIS_IZQ', r'\('),
            ('PARENTESIS_DER', r'\)'),
            ('LLAVE_IZQ', r'\{'),
            ('LLAVE_DER', r'\}'),
            ('CORCHETE_IZQ', r'\['),
            ('CORCHETE_DER', r'\]'),
            ('SEPARADOR', r','),
            # Espacios y cosas desconocidas
            # El \r? permite archivos con saltos de linea estilo Windows (\r\n)
            ('SALTO_LINEA', r'\r?\n'),
            ('ESPACIO', r'[ \t]+'),
            ('PUNTO', r'\.'),
            ('DESCONOCIDO', r'.'),
        ]

    def obtenerPatronMaestro(self):
        lista_patrones = []
        # Etiqueta o Nombra las expresiones
        for i in self.familia_patron:
            familia = i[0]
            patron = i[1]
            grupo_nombrado = "(?P<" + familia + ">" + patron + ")"
            lista_patrones.append(grupo_nombrado)

        reglas_lexicas = ""
        es_primer_elemento = True
        # Une todos los grupos nombrados con el operador '|'
        for i in lista_patrones:
            if es_primer_elemento:
                reglas_lexicas = i
                es_primer_elemento = False
            else:
                reglas_lexicas = reglas_lexicas + "|" + i
        return reglas_lexicas  # Devuelve un string
