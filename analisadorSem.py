import sys
from analisadorLex import tokenizar, reglas_lexicas, familia_patron
from analisadorSin import analizar_sintaxis
from verificador import analizar_codigo, imprimir_reporte

def es_contenedor(tipo):
    return tipo is not None and tipo.endswith('[]')


def elemento_de(tipo):
    # 'double[]' -> 'double'     '?[]' -> None
    base = tipo[:-2]
    return None if base == '?' else base


def nombre_tipo(tipo):
    if tipo is None:
        return 'desconocido'
    if tipo == '?[]':
        return 'contenedor vacío'
    if es_contenedor(tipo):
        return 'contenedor de ' + tipo[:-2]
    return tipo


# ==============================================================
#  TABLA DE SÍMBOLOS: la libreta donde se anota cada variable/función
# ==============================================================
class TablaSimbolos:
    def __init__(self):
        self.ambitos = [{}]       # pila de diccionarios: el último es el ámbito actual
        self.nombres = ['global']
        self.historial = []       # (ámbito, nombre, tipo, línea) para mostrar la tabla al final

    def entrar(self, nombre):
        self.ambitos.append({})
        self.nombres.append(nombre)

    def salir(self):
        self.ambitos.pop()
        self.nombres.pop()

    def declarar(self, nombre, tipo, linea, parametros=None):
        # Si ya existe en este ámbito se actualiza (en R una variable puede cambiar de valor)
        self.ambitos[-1][nombre] = {'tipo': tipo, 'linea': linea, 'parametros': parametros}
        self.historial = [h for h in self.historial if not (h[0] == self.nombres[-1] and h[1] == nombre)]
        self.historial.append((self.nombres[-1], nombre, tipo, linea, parametros))

    def buscar(self, nombre):
        # Primero en el ámbito actual, luego hacia afuera (hasta el global)
        for ambito in reversed(self.ambitos):
            if nombre in ambito:
                return ambito[nombre]
        return None


# ==============================================================
#  ANALIZADOR SEMÁNTICO: recorre el árbol del sintáctico
# ==============================================================
class AnalizadorSemantico:
    def __init__(self):
        self.tabla = TablaSimbolos()
        self.errores = []         # (línea, mensaje)
        self.en_funcion = 0       # >0 cuando estamos dentro del cuerpo de una función
        self.pendientes = []      # funciones globales: su cuerpo se revisa al final

    def error(self, linea, mensaje):
        self.errores.append((linea, mensaje))

    # ---------------- programa y sentencias ----------------
    def analizar(self, arbol):
        for sentencia in arbol.hijos:
            self.sentencia(sentencia)
        # Los cuerpos de funciones se revisan al final, cuando ya existen todas las
        # variables y funciones globales (una función puede usar algo definido después).
        while self.pendientes:
            nombre, nodo = self.pendientes.pop(0)
            self.cuerpo_funcion(nombre, nodo)
        self.errores = sorted(set(self.errores))
        return self.errores

    def sentencia(self, nodo):
        tipo = nodo.tipo
        if tipo == 'Asignacion':
            self.asignacion(nodo)
        elif tipo == 'If':
            self.sentencia_if(nodo)
        elif tipo == 'For':
            self.sentencia_for(nodo)
        elif tipo == 'Print':
            self.expresion(nodo.hijos[0])
        elif tipo == 'Return':
            if self.en_funcion == 0:
                self.error(nodo.linea, "'return' solo se puede usar dentro de una función")
            self.expresion(nodo.hijos[0])
        elif tipo == 'Bloque':
            for hijo in nodo.hijos:
                self.sentencia(hijo)
        else:
            self.expresion(nodo)      # por ejemplo una llamada suelta:  f(1, 2)

    # ---------------- asignación ----------------
    def asignacion(self, nodo):
        destino, valor = nodo.hijos

        if valor.tipo == 'Funcion':
            if destino.tipo != 'Variable':
                self.error(nodo.linea, "una función solo se puede guardar en una variable, no en una posición")
                return
            self.definir_funcion(destino.valor, valor, nodo.linea)
            return

        tipo_valor = self.expresion(valor)

        if destino.tipo == 'Indice':
            self.asignar_posicion(destino, tipo_valor, nodo.linea)
        else:
            self.tabla.declarar(destino.valor, tipo_valor, nodo.linea)

    def asignar_posicion(self, destino, tipo_valor, linea):
        # v[2] = valor
        variable, indice = destino.hijos
        simbolo = self.tabla.buscar(variable.valor)
        if simbolo is None:
            self.error(variable.linea, "la variable '" + variable.valor + "' no está definida")
        elif simbolo['tipo'] == 'funcion':
            self.error(variable.linea, "'" + variable.valor + "' es una función, no un contenedor")
        elif simbolo['tipo'] is not None and not es_contenedor(simbolo['tipo']):
            self.error(variable.linea, "'" + variable.valor + "' es " + nombre_tipo(simbolo['tipo']) +
                       ", solo se puede asignar a una posición de un contenedor")
        else:
            esperado = elemento_de(simbolo['tipo']) if simbolo['tipo'] else None
            if es_contenedor(tipo_valor):
                self.error(linea, "a una posición solo se le puede asignar un double o un string")
            elif esperado and tipo_valor and tipo_valor != esperado:
                self.error(linea, "'" + variable.valor + "' es un contenedor de " + esperado +
                           " pero se le asigna un " + tipo_valor)
        self.revisar_indice(indice)

    # ---------------- funciones ----------------
    def definir_funcion(self, nombre, nodo, linea):
        parametros, cuerpo = nodo.hijos
        nombres = [p.valor for p in parametros.hijos]
        for i, p in enumerate(nombres):
            if p in nombres[:i]:
                self.error(parametros.hijos[i].linea, "el parámetro '" + p + "' está repetido")
        # Se anota ANTES de revisar el cuerpo para que la función se pueda llamar a sí misma
        self.tabla.declarar(nombre, 'funcion', linea, len(nombres))
        if self.en_funcion > 0:
            self.cuerpo_funcion(nombre, nodo)       # función dentro de función: de una vez
        else:
            self.pendientes.append((nombre, nodo))

    def cuerpo_funcion(self, nombre, nodo):
        parametros, cuerpo = nodo.hijos
        self.tabla.entrar(nombre)
        for p in parametros.hijos:
            self.tabla.declarar(p.valor, None, p.linea)     # su tipo depende de quien llame
        self.en_funcion += 1
        for sentencia in cuerpo.hijos:
            self.sentencia(sentencia)
        self.en_funcion -= 1
        self.tabla.salir()

    # ---------------- if / for ----------------
    def sentencia_if(self, nodo):
        self.condicion(nodo.hijos[0])
        self.sentencia(nodo.hijos[1])
        if len(nodo.hijos) > 2:
            sino = nodo.hijos[2].hijos[0]           # un If (else if) o un Bloque
            self.sentencia_if(sino) if sino.tipo == 'If' else self.sentencia(sino)

    def condicion(self, nodo):
        if nodo.tipo == 'Logico':
            self.condicion(nodo.hijos[0])
            self.condicion(nodo.hijos[1])
            return
        izq = self.expresion(nodo.hijos[0])
        der = self.expresion(nodo.hijos[1])
        if es_contenedor(izq) or es_contenedor(der):
            self.error(nodo.linea, "no se puede comparar un contenedor completo; compara una posición, "
                                   "por ejemplo v[1]")
        elif izq and der and izq != der:
            self.error(nodo.linea, "no se puede comparar " + izq + " con " + der + " (" + nodo.valor + ")")

    def sentencia_for(self, nodo):
        variable, rango, cuerpo = nodo.hijos
        tipo_variable = None

        if rango.tipo == 'Rango':
            for extremo in rango.hijos:
                t = self.expresion(extremo)
                if t is not None and t != 'double':
                    self.error(rango.linea, "los extremos del rango deben ser double, no " + nombre_tipo(t))
            tipo_variable = 'double'
        else:
            t = self.expresion(rango)
            if es_contenedor(t):
                tipo_variable = elemento_de(t)
            elif t is not None:
                self.error(rango.linea, "el for solo puede recorrer un rango (1:n) o un contenedor, no " +
                           nombre_tipo(t))

        self.tabla.declarar(variable.valor, tipo_variable, variable.linea)
        self.sentencia(cuerpo)

    # ---------------- expresiones: regresan su tipo ----------------
    def expresion(self, nodo):
        tipo = nodo.tipo

        if tipo == 'Double':
            return 'double'
        if tipo == 'String':
            return 'string'
        if tipo == 'Agrupacion':
            return self.expresion(nodo.hijos[0])

        if tipo == 'Variable':
            simbolo = self.tabla.buscar(nodo.valor)
            if simbolo is None:
                self.error(nodo.linea, "la variable '" + nodo.valor + "' no está definida")
                return None
            if simbolo['tipo'] == 'funcion':
                self.error(nodo.linea, "'" + nodo.valor + "' es una función; para usarla escribe " +
                           nodo.valor + "(...)")
                return None
            return simbolo['tipo']

        if tipo == 'Negativo':
            t = self.expresion(nodo.hijos[0])
            self.exigir_double(t, nodo.linea, "el signo '-'")
            return 'double'

        if tipo == 'Operacion':
            izq = self.expresion(nodo.hijos[0])
            der = self.expresion(nodo.hijos[1])
            self.exigir_double(izq, nodo.linea, "el operador '" + nodo.valor + "'")
            self.exigir_double(der, nodo.linea, "el operador '" + nodo.valor + "'")
            if nodo.valor == '/' and nodo.hijos[1].tipo == 'Double' and float(nodo.hijos[1].valor) == 0:
                self.error(nodo.linea, "división entre cero")
            return 'double'

        if tipo == 'Indice':
            return self.indice(nodo)

        if tipo == 'Contenedor':
            return self.contenedor(nodo)

        if tipo == 'Length':
            t = self.expresion(nodo.hijos[0])
            if t is not None and t != 'string' and not es_contenedor(t):
                self.error(nodo.linea, "length necesita un contenedor o un string, no " + nombre_tipo(t))
            return 'double'

        if tipo == 'Llamada':
            return self.llamada(nodo)

        return None

    def exigir_double(self, tipo, linea, quien):
        if tipo is None or tipo == 'double':
            return
        self.error(linea, quien + " solo trabaja con double, pero se encontró " + nombre_tipo(tipo))

    def indice(self, nodo):
        variable, posicion = nodo.hijos
        t = self.expresion(variable)
        self.revisar_indice(posicion)
        if t is None:
            return None
        if not es_contenedor(t):
            self.error(nodo.linea, "solo se puede usar [ ] en un contenedor, y '" + variable.valor +
                       "' es " + nombre_tipo(t))
            return None
        return elemento_de(t)

    def revisar_indice(self, posicion):
        t = self.expresion(posicion)
        if t is not None and t != 'double':
            self.error(posicion.linea, "la posición dentro de [ ] debe ser double, no " + nombre_tipo(t))

    def contenedor(self, nodo):
        tipos = []
        for hijo in nodo.hijos:
            t = self.expresion(hijo)
            if es_contenedor(t):
                t = elemento_de(t)      # c(c(1,2),3) se aplana igual que en R
            if t is not None:
                tipos.append((t, hijo.linea))
        if not tipos:
            return '?[]'
        base = tipos[0][0]
        for t, linea in tipos:
            if t != base:
                self.error(linea, "un contenedor c() solo admite un tipo de dato, pero mezcla " +
                           base + " con " + t)
                break
        return base + '[]'

    def llamada(self, nodo):
        for argumento in nodo.hijos:
            self.expresion(argumento)       # se revisan siempre (variables no definidas, tipos...)
        simbolo = self.tabla.buscar(nodo.valor)
        if simbolo is None:
            self.error(nodo.linea, "la función '" + nodo.valor + "' no está definida")
        elif simbolo['tipo'] != 'funcion':
            self.error(nodo.linea, "'" + nodo.valor + "' no es una función, es " + nombre_tipo(simbolo['tipo']))
        elif simbolo['parametros'] != len(nodo.hijos):
            self.error(nodo.linea, "la función '" + nodo.valor + "' recibe " + str(simbolo['parametros']) +
                       " argumento(s) pero se llamó con " + str(len(nodo.hijos)))
        return None


def analizar_semantica(arbol):
    analizador = AnalizadorSemantico()
    errores = analizador.analizar(arbol)
    return errores, analizador.tabla


# ==============================================================
#  REPORTE
# ==============================================================
def descripcion_simbolo(tipo, parametros):
    if tipo == 'funcion':
        return 'función de ' + str(parametros) + ' parámetro(s)'
    return nombre_tipo(tipo)


def imprimir_semantico(lineas, errores, tabla):
    por_linea = {}
    for linea, mensaje in errores:
        por_linea.setdefault(linea, []).append(mensaje)

    print('\nANÁLISIS SEMÁNTICO\n')
    total_codigo = 0
    for numero, texto in enumerate(lineas, 1):
        if texto.strip() == '':
            continue
        total_codigo += not texto.strip().startswith('#')
        mal = numero in por_linea
        print('Línea ' + str(numero).rjust(3) + '  ' + ('[ERROR]' if mal else '[OK]').ljust(9) + ' ' + texto.rstrip())
        for mensaje in por_linea.get(numero, []):
            print(' ' * 21 + '-> Error semántico: ' + mensaje)

    print('\nTABLA DE SÍMBOLOS\n')
    print('  ' + 'Ámbito'.ljust(12) + 'Nombre'.ljust(14) + 'Tipo'.ljust(26) + 'Línea')
    for ambito, nombre, tipo, linea, parametros in tabla.historial:
        print('  ' + ambito.ljust(12) + nombre.ljust(14) + descripcion_simbolo(tipo, parametros).ljust(26) + str(linea))

    if errores:
        print('\nRESULTADO: ' + str(len(errores)) + ' error(es) semántico(s).\n')
    else:
        print('\nRESULTADO: correcto. Sin errores semánticos.\n')


# ------------------------------------------------------------
# Punto de entrada:
#     python analisadorSemantico.py archivo.txt
# Primero corre el léxico y el sintáctico; solo si pasan, hace el semántico.
# Si no le das archivo, usa prueba.txt
# ------------------------------------------------------------
if __name__ == '__main__':
    argumentos = [a for a in sys.argv[1:] if not a.startswith('--')]
    ruta = argumentos[0] if argumentos else 'prueba.txt'

    try:
        with open(ruta, 'r', encoding='utf-8') as archivo:
            codigo = archivo.read()
    except FileNotFoundError:
        print("No se encontró el archivo '" + ruta + "'")
        sys.exit(1)

    resultado = analizar_codigo(codigo)
    if resultado['lexico'] is not None or resultado['errores']:
        imprimir_reporte(resultado)
        print('Corrige primero los errores léxicos/sintácticos; el semántico necesita un programa bien escrito.\n')
        sys.exit(1)

    codigo_limpio = '\n'.join(resultado['lineas'])
    arbol = analizar_sintaxis(tokenizar(codigo_limpio, reglas_lexicas, familia_patron))
    errores, tabla = analizar_semantica(arbol)
    imprimir_semantico(resultado['lineas'], errores, tabla)