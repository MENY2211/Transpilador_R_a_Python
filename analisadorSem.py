import sys
from analisadorLex import tokenizar, reglas_lexicas, familia_patron
from analisadorSin import analizar_sintaxis, imprimir_lineas, linea_lexica, ErrorSintactico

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

    def entrar(self, nombre):
        self.ambitos.append({})
        self.nombres.append(nombre)

    def salir(self):
        self.ambitos.pop()
        self.nombres.pop()

    def declarar(self, nombre, tipo, linea, parametros=None):
        # Si ya existe en este ámbito se actualiza (en R una variable puede cambiar de valor)
        self.ambitos[-1][nombre] = {'tipo': tipo, 'linea': linea, 'parametros': parametros}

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
    def __init__(self, tipo_retorno=None, requisitos=None):
        self.tabla = TablaSimbolos()
        self.errores = []         # (línea, mensaje)
        self.en_funcion = 0       # >0 cuando estamos dentro del cuerpo de una función
        self.pendientes = []      # funciones globales: su cuerpo se revisa al final
        self.tipo_retorno = tipo_retorno or {}   # función -> tipo que devuelve (de la pasada anterior)
        self.retornos_vistos = {}                # función -> tipos de sus return
        self.pila_funciones = []                 # función cuyo cuerpo se está revisando
        self.requisitos = requisitos or {}       # función -> {posición del parámetro: tipo que exige}
        self.usos_vistos = {}                    # función -> {posición: tipos con los que se usa}
        self.parametros_actuales = []            # nombres de los parámetros de la función en curso
        self.retornos_param = {}                 # función -> por cada return: posición del parámetro que devuelve (o None)
        self.globales_usadas = {}                # función -> variables globales que usa su cuerpo
        self.llamadas_de = {}                    # función -> funciones que llama su cuerpo
        self.llamadas_raiz = []                  # (función, línea, globales ya definidas) fuera de funciones

    def error(self, linea, mensaje):
        self.errores.append((linea, mensaje))

    def registrar_global(self, nombre):
        # Dentro de una función: anota si 'nombre' es una variable global
        if not self.pila_funciones:
            return
        for i in range(len(self.tabla.ambitos) - 1, -1, -1):
            if nombre in self.tabla.ambitos[i]:
                if i == 0:
                    self.globales_usadas.setdefault(self.pila_funciones[0], set()).add(nombre)
                return

    def revisar_llamadas_raiz(self):
        # En R una función falla si usa una global que todavía no existe al llamarla
        for nombre, clave, linea, definidas in self.llamadas_raiz:
            visitadas, pila = set(), [clave]
            while pila:
                actual = pila.pop()
                if actual in visitadas:
                    continue
                visitadas.add(actual)
                via = '' if actual == clave else " (a través de '" + actual.split('@')[0] + "')"
                for variable in sorted(self.globales_usadas.get(actual, ())):
                    if variable not in definidas:
                        self.error(linea, "la función '" + nombre + "' usa la variable '" + variable +
                                   "', que todavía no está definida" + via)
                for destino, clave_destino in sorted(self.llamadas_de.get(actual, ()), key=str):
                    if destino not in definidas:
                        self.error(linea, "la función '" + nombre + "' llama a '" + destino +
                                   "', que todavía no está definida" + via)
                    else:
                        pila.append(clave_destino)

    def registrar_uso(self, nodo, tipo):
        # Si 'nodo' es un parámetro de la función en curso, anota qué tipo exige su uso
        # (por ejemplo, si se suma con un número, debe recibir un número)
        if tipo not in ('double', 'string') or not self.pila_funciones or nodo.tipo != 'Variable':
            return
        nombres = self.parametros_actuales[-1]
        simbolo = self.tabla.buscar(nodo.valor)
        if nodo.valor in nombres and simbolo is not None and simbolo['tipo'] is None:
            usos = self.usos_vistos.setdefault(self.pila_funciones[-1], {})
            usos.setdefault(nombres.index(nodo.valor), []).append(tipo)

    def requisitos_aprendidos(self):
        # Tipo que exige cada parámetro: solo si TODOS sus usos piden el mismo tipo
        resultado = {}
        for funcion, por_posicion in self.usos_vistos.items():
            for posicion, tipos in por_posicion.items():
                if len(set(tipos)) == 1:
                    resultado.setdefault(funcion, {})[posicion] = tipos[0]
        return resultado

    def posicion_parametro(self, nodo):
        # Si 'nodo' vale lo mismo que un parámetro de la función en curso (a, (a), f(a) con
        # f devolviendo su parámetro) regresa la posición de ese parámetro; si no, None
        if nodo.tipo == 'Agrupacion':
            return self.posicion_parametro(nodo.hijos[0])
        if nodo.tipo == 'Variable' and nodo.valor in self.parametros_actuales[-1]:
            simbolo = self.tabla.buscar(nodo.valor)
            if simbolo is not None and simbolo['tipo'] is None:
                return self.parametros_actuales[-1].index(nodo.valor)
        if nodo.tipo == 'Llamada':
            devuelve = self.tipo_retorno.get(self.clave_de(nodo.valor))
            if devuelve is not None and devuelve.startswith('param:'):
                i = int(devuelve[6:])
                if i < len(nodo.hijos):
                    return self.posicion_parametro(nodo.hijos[i])
        return None

    def tipos_de_retorno(self):
        # Tipo que devuelve cada función: solo si TODOS sus return dan el mismo tipo conocido
        resultado = {}
        for nombre, tipos in self.retornos_vistos.items():
            posiciones = self.retornos_param.get(nombre, [])
            if posiciones and None not in posiciones and len(set(posiciones)) == 1:
                resultado[nombre] = 'param:' + str(posiciones[0])    # su tipo es el del argumento
            elif None not in tipos and len(set(tipos)) == 1:
                resultado[nombre] = tipos[0]
            elif None not in tipos and any(t.startswith('string') for t in tipos) \
                    and any(t.startswith('double') for t in tipos):
                resultado[nombre] = 'mixto'      # devuelve texto y números según el caso
        return resultado

    # ---------------- programa y sentencias ----------------
    def analizar(self, arbol):
        for sentencia in arbol.hijos:
            self.sentencia(sentencia)
        # Los cuerpos de funciones se revisan al final, cuando ya existen todas las
        # variables y funciones globales (una función puede usar algo definido después).
        while self.pendientes:
            nombre, clave, nodo = self.pendientes.pop(0)
            self.cuerpo_funcion(nombre, clave, nodo)
        self.revisar_llamadas_raiz()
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
            t = self.expresion(nodo.hijos[0])
            if self.pila_funciones:
                self.retornos_vistos.setdefault(self.pila_funciones[-1], []).append(t)
                # ¿devuelve un parámetro tal cual?  return(a)
                posicion = self.posicion_parametro(nodo.hijos[0])
                self.retornos_param.setdefault(self.pila_funciones[-1], []).append(posicion)
        elif tipo == 'Bloque':
            for hijo in nodo.hijos:
                self.sentencia(hijo)
        else:
            self.expresion(nodo)      # por ejemplo un c(1, 2) suelto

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
        self.registrar_global(variable.valor)
        if simbolo is None:
            self.error(variable.linea, "la variable '" + variable.valor + "' no está definida")
        elif simbolo['tipo'] == 'funcion':
            self.error(variable.linea, "'" + variable.valor + "' es una función, no un contenedor")
        elif simbolo['tipo'] is not None and not es_contenedor(simbolo['tipo']):
            self.error(variable.linea, "'" + variable.valor + "' es " + nombre_tipo(simbolo['tipo']) +
                       ", solo se puede asignar a una posición de un contenedor")
        else:
            if simbolo['tipo'] == '?[]' and tipo_valor in ('double', 'string'):
                simbolo['tipo'] = tipo_valor + '[]'      # v = c() toma el tipo de su primer elemento
            esperado = elemento_de(simbolo['tipo']) if simbolo['tipo'] else None
            if es_contenedor(tipo_valor):
                self.error(linea, "a una posición solo se le puede asignar un double o un string")
            elif esperado and tipo_valor and tipo_valor != esperado:
                self.error(linea, "'" + variable.valor + "' es un contenedor de " + esperado +
                           " pero se le asigna un " + tipo_valor)
        self.revisar_indice(indice, asignacion=True)

    # ---------------- funciones ----------------
    def definir_funcion(self, nombre, nodo, linea):
        parametros, cuerpo = nodo.hijos
        nombres = [p.valor for p in parametros.hijos]
        for i, p in enumerate(nombres):
            if p in nombres[:i]:
                self.error(parametros.hijos[i].linea, "el parámetro '" + p + "' está repetido")
        # Se anota ANTES de revisar el cuerpo para que la función se pueda llamar a sí misma
        # Los tipos aprendidos se guardan por DEFINICIÓN (nombre@línea), no por nombre:
        # dos funciones con el mismo nombre no se mezclan
        clave = nombre + '@' + str(linea)
        self.tabla.declarar(nombre, 'funcion', linea, len(nombres))
        self.tabla.ambitos[-1][nombre]['clave'] = clave
        if self.en_funcion > 0:
            self.cuerpo_funcion(nombre, clave, nodo)       # función dentro de función: de una vez
        else:
            self.pendientes.append((nombre, clave, nodo))

    def clave_de(self, nombre):
        # Definición a la que apunta 'nombre' en este momento (None si no es una función)
        simbolo = self.tabla.buscar(nombre)
        if simbolo is not None and simbolo['tipo'] == 'funcion':
            return simbolo.get('clave')
        return None

    def cuerpo_funcion(self, nombre, clave, nodo):
        parametros, cuerpo = nodo.hijos
        self.tabla.entrar(nombre)
        for p in parametros.hijos:
            self.tabla.declarar(p.valor, None, p.linea)     # su tipo depende de quien llame
        self.en_funcion += 1
        self.pila_funciones.append(clave)
        self.parametros_actuales.append([p.valor for p in parametros.hijos])
        for sentencia in cuerpo.hijos:
            self.sentencia(sentencia)
        self.parametros_actuales.pop()
        self.pila_funciones.pop()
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
        self.registrar_uso(nodo.hijos[0], der)
        self.registrar_uso(nodo.hijos[1], izq)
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
                self.registrar_uso(extremo, 'double')
                if t is not None and t != 'double':
                    self.error(rango.linea, "los extremos del rango deben ser double, no " + nombre_tipo(t))
            tipo_variable = 'double'
        else:
            t = self.expresion(rango)
            # en R, for recorre un contenedor o un solo valor (una vuelta)
            tipo_variable = elemento_de(t) if es_contenedor(t) else t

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
            self.registrar_global(nodo.valor)
            return simbolo['tipo']

        if tipo == 'Negativo':
            t = self.expresion(nodo.hijos[0])
            self.exigir_double(t, nodo.linea, "el signo '-'")
            self.registrar_uso(nodo.hijos[0], 'double')
            return t if es_contenedor(t) else 'double'       # -v sigue siendo contenedor

        if tipo == 'Operacion':
            izq = self.expresion(nodo.hijos[0])
            der = self.expresion(nodo.hijos[1])
            self.revisar_mixto(nodo.hijos[0], nodo.linea, "el operador '" + nodo.valor + "'")
            self.revisar_mixto(nodo.hijos[1], nodo.linea, "el operador '" + nodo.valor + "'")
            self.exigir_double(izq, nodo.linea, "el operador '" + nodo.valor + "'")
            self.exigir_double(der, nodo.linea, "el operador '" + nodo.valor + "'")
            self.registrar_uso(nodo.hijos[0], 'double')
            self.registrar_uso(nodo.hijos[1], 'double')
            # como en R, operar un contenedor de números con otro valor da otro contenedor
            return 'double[]' if es_contenedor(izq) or es_contenedor(der) else 'double'

        if tipo == 'Indice':
            return self.indice(nodo)

        if tipo == 'Contenedor':
            return self.contenedor(nodo)

        if tipo == 'Length':
            self.expresion(nodo.hijos[0])      # en R, length acepta cualquier valor
            return 'double'

        if tipo == 'Llamada':
            return self.llamada(nodo)

        return None

    def revisar_mixto(self, nodo, linea, quien):
        # f(...) cuyos return mezclan string y double: en R falla si devuelve el string
        if nodo.tipo == 'Llamada' and self.tipo_retorno.get(self.clave_de(nodo.valor)) == 'mixto':
            self.error(linea, quien + " solo trabaja con double, pero '" + nodo.valor +
                       "' puede devolver string o double")

    def exigir_double(self, tipo, linea, quien):
        if tipo is None or tipo in ('double', 'double[]', '?[]'):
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

    def revisar_indice(self, posicion, asignacion=False):
        # posición literal: debe ser entero (no 1.5); al asignar tampoco puede ser negativa
        # (leer v[-1] sí se permite, como en R)
        if posicion.tipo == 'Double' and '.' in str(posicion.valor):
            self.error(posicion.linea, "la posición dentro de [ ] debe ser un entero, no " + str(posicion.valor))
        if asignacion and posicion.tipo == 'Negativo' and posicion.hijos[0].tipo == 'Double':
            self.error(posicion.linea, "la posición dentro de [ ] no puede ser negativa al asignar")
        t = self.expresion(posicion)
        self.registrar_uso(posicion, 'double')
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
        # se revisan siempre (variables no definidas, tipos...)
        tipos_args = [self.expresion(argumento) for argumento in nodo.hijos]
        simbolo = self.tabla.buscar(nodo.valor)
        if simbolo is None:
            self.error(nodo.linea, "la función '" + nodo.valor + "' no está definida")
        elif simbolo['tipo'] != 'funcion':
            self.error(nodo.linea, "'" + nodo.valor + "' no es una función, es " + nombre_tipo(simbolo['tipo']))
        elif simbolo['parametros'] != len(nodo.hijos):
            self.error(nodo.linea, "la función '" + nodo.valor + "' recibe " + str(simbolo['parametros']) +
                       " argumento(s) pero se llamó con " + str(len(nodo.hijos)))
        else:
            # cada argumento debe ser del tipo que la función exige a ese parámetro
            for i, t in enumerate(tipos_args):
                exigido = self.requisitos.get(simbolo.get('clave'), {}).get(i)
                if (t is not None and exigido and t != exigido
                        and not (exigido == 'double' and t in ('double[]', '?[]'))):
                    self.error(nodo.linea, "el argumento " + str(i + 1) + " de '" + nodo.valor +
                               "' debe ser " + exigido + ", pero se pasó " + nombre_tipo(t))
        if simbolo is not None and simbolo['tipo'] == 'funcion':
            if self.pila_funciones:
                if nodo.valor in self.tabla.ambitos[0]:    # una función local no cuenta
                    local = any(nodo.valor in a for a in self.tabla.ambitos[1:])
                    if not local:
                        self.llamadas_de.setdefault(self.pila_funciones[0], set()).add((nodo.valor, simbolo.get('clave')))
            elif self.en_funcion == 0:
                self.llamadas_raiz.append((nodo.valor, simbolo.get('clave'), nodo.linea, set(self.tabla.ambitos[0])))
            tipo = self.tipo_retorno.get(simbolo.get('clave'))    # lo que devuelve su return, si se sabe
            if tipo is not None and tipo.startswith('param:'):
                posicion = int(tipo[6:])
                return tipos_args[posicion] if posicion < len(tipos_args) else None
            return None if tipo == 'mixto' else tipo
        return None


def analizar_semantica(arbol):
    # Se revisa varias veces: cada pasada aprende qué tipo devuelve cada función y qué tipo
    # exige cada parámetro, y la siguiente lo usa. Se detiene cuando ya no cambia nada.
    retornos, requisitos = {}, {}
    for _ in range(5):
        analizador = AnalizadorSemantico(retornos, requisitos)
        errores = analizador.analizar(arbol)
        nuevos = (analizador.tipos_de_retorno(), analizador.requisitos_aprendidos())
        if nuevos == (retornos, requisitos):
            break
        retornos, requisitos = nuevos
    return errores


# ==============================================================
#  REPORTE
# ==============================================================
def imprimir_semantico(lineas, errores):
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

    if errores:
        print('\nRESULTADO: ' + str(len(errores)) + ' error(es) semántico(s).\n')
    else:
        print('\nRESULTADO: correcto. Sin errores semánticos.\n')


# ------------------------------------------------------------
# Punto de entrada:
#     python analisadorSemantico.py archivo.txt
# Corre léxico -> sintáctico -> semántico. Se detiene en el primer error.
# Si no le das archivo, usa prueba.txt
# ------------------------------------------------------------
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
    except ValueError as error:                      # error léxico
        imprimir_lineas(codigo, error, linea_lexica(codigo))
        sys.exit(1)
    except ErrorSintactico as error:
        imprimir_lineas(codigo, error)
        sys.exit(1)

    errores = analizar_semantica(arbol)
    imprimir_semantico(codigo.split('\n'), errores)
