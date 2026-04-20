from flask import Flask, render_template, request, jsonify, Response
import sqlite3
from datetime import datetime

app = Flask(__name__)
DATABASE = 'inventario.db'

def get_db_connection():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row 
    return conn

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/api/inicializar', methods=['POST'])
def inicializar():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Tabla actualizada con Marca y Modelo
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS productos (
            codigo TEXT PRIMARY KEY,
            nombre TEXT NOT NULL,
            marca TEXT,
            modelo TEXT,
            stock_min INTEGER DEFAULT 0,
            fecha_creacion TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS movimientos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo TEXT,
            fecha DATE,
            tipo TEXT,
            cantidad REAL,
            observaciones TEXT,
            timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (codigo) REFERENCES productos (codigo)
        )
    ''')
    
    conn.commit()
    conn.close()
    
    return jsonify({"mensaje": "Sistema inicializado correctamente con la nueva estructura."})

@app.route('/api/productos', methods=['POST'])
def registrar_producto():
    datos = request.json
    conn = get_db_connection()
    
    try:
        conn.execute(
            'INSERT INTO productos (codigo, nombre, marca, modelo, stock_min) VALUES (?, ?, ?, ?, ?)',
            (datos['codigo'], datos['nombre'], datos.get('marca', ''), datos.get('modelo', ''), datos['stockMin'])
        )
        conn.commit()
        mensaje = "Producto registrado correctamente."
        error = False
    except sqlite3.IntegrityError:
        mensaje = "Ya existe un producto con este código."
        error = True
    finally:
        conn.close()
        
    if error:
        return jsonify({"error": mensaje}), 400
    return jsonify({"mensaje": mensaje})

@app.route('/api/movimientos', methods=['POST'])
def registrar_movimiento():
    datos = request.json
    conn = get_db_connection()
    
    producto = conn.execute('SELECT * FROM productos WHERE codigo = ?', (datos['codigo'],)).fetchone()
    if not producto:
        conn.close()
        return jsonify({"error": "El producto no existe. Regístrelo primero."}), 400

    if datos['tipo'] == 'SALIDA':
        stock_actual = conn.execute('''
            SELECT COALESCE(SUM(
                CASE WHEN tipo = 'INGRESO' THEN cantidad
                     WHEN tipo = 'SALIDA' THEN -cantidad ELSE 0 END
            ), 0) FROM movimientos WHERE codigo = ?
        ''', (datos['codigo'],)).fetchone()[0]
        
        if stock_actual < datos['cantidad']:
            conn.close()
            return jsonify({"error": f"Stock insuficiente. Disponible: {stock_actual}"}), 400

    conn.execute(
        'INSERT INTO movimientos (codigo, fecha, tipo, cantidad, observaciones) VALUES (?, ?, ?, ?, ?)',
        (datos['codigo'], datos['fecha'], datos['tipo'], datos['cantidad'], datos.get('observaciones', ''))
    )
    conn.commit()
    conn.close()
    
    return jsonify({"mensaje": "Movimiento registrado correctamente."})

@app.route('/api/stock', methods=['GET'])
def obtener_stock():
    conn = get_db_connection()
    query = '''
        SELECT p.codigo, p.nombre, p.marca, p.modelo, p.stock_min,
               COALESCE(SUM(
                   CASE WHEN m.tipo = 'INGRESO' THEN m.cantidad
                        WHEN m.tipo = 'SALIDA' THEN -m.cantidad ELSE 0 END
               ), 0) as cantidad
        FROM productos p
        LEFT JOIN movimientos m ON p.codigo = m.codigo
        GROUP BY p.codigo
        ORDER BY p.nombre
    '''
    productos = conn.execute(query).fetchall()
    conn.close()
    return jsonify([dict(p) for p in productos])

@app.route('/api/dashboard', methods=['GET'])
def dashboard():
    conn = get_db_connection()
    total_productos = conn.execute('SELECT COUNT(*) FROM productos').fetchone()[0]
    total_movimientos = conn.execute('SELECT COUNT(*) FROM movimientos').fetchone()[0]
    
    query_stock = '''
        SELECT p.stock_min,
               COALESCE(SUM(
                   CASE WHEN m.tipo = 'INGRESO' THEN m.cantidad
                        WHEN m.tipo = 'SALIDA' THEN -m.cantidad ELSE 0 END
               ), 0) as cantidad
        FROM productos p LEFT JOIN movimientos m ON p.codigo = m.codigo GROUP BY p.codigo
    '''
    stocks = conn.execute(query_stock).fetchall()
    conn.close()

    sin_stock = sum(1 for s in stocks if s['cantidad'] <= 0)
    stock_bajo = sum(1 for s in stocks if 0 < s['cantidad'] <= s['stock_min'])

    return jsonify({
        "totalProductos": total_productos,
        "totalMovimientos": total_movimientos,
        "sinStock": sin_stock,
        "stockBajo": stock_bajo
    })

@app.route('/api/productos/buscar-codigo', methods=['GET'])
def buscar_codigo():
    codigo = request.args.get('codigo', '').upper() + '%'
    conn = get_db_connection()
    productos = conn.execute('SELECT codigo, nombre, marca, modelo FROM productos WHERE codigo LIKE ? LIMIT 10', (codigo,)).fetchall()
    conn.close()
    return jsonify([dict(p) for p in productos])

@app.route('/api/productos/buscar', methods=['GET'])
def buscar_producto():
    q = '%' + request.args.get('q', '').lower() + '%'
    conn = get_db_connection()
    
    query = '''
        SELECT p.codigo, p.nombre, p.marca, p.modelo, p.stock_min,
               COALESCE(SUM(CASE WHEN m.tipo = 'INGRESO' THEN m.cantidad WHEN m.tipo = 'SALIDA' THEN -m.cantidad ELSE 0 END), 0) as cantidad
        FROM productos p
        LEFT JOIN movimientos m ON p.codigo = m.codigo
        WHERE LOWER(p.codigo) LIKE ? OR LOWER(p.nombre) LIKE ? OR LOWER(p.marca) LIKE ? OR LOWER(p.modelo) LIKE ?
        GROUP BY p.codigo
    '''
    resultados = conn.execute(query, (q, q, q, q)).fetchall()
    conn.close()
    
    return jsonify([[r['codigo'], r['nombre'], r['marca'], r['modelo'], r['stock_min'], r['cantidad']] for r in resultados])

@app.route('/api/historial', methods=['POST'])
def historial():
    filtros = request.json
    tipo = filtros.get('tipo', '')
    fecha_desde = filtros.get('fechaDesde', '')
    fecha_hasta = filtros.get('fechaHasta', '')
    
    query = '''
        SELECT m.fecha, m.codigo, p.nombre as producto, m.tipo, m.cantidad, m.observaciones
        FROM movimientos m
        JOIN productos p ON m.codigo = p.codigo
        WHERE m.fecha >= ? AND m.fecha <= ?
    '''
    params = [fecha_desde, fecha_hasta]
    
    if tipo:
        query += ' AND m.tipo = ?'
        params.append(tipo)
        
    query += ' ORDER BY m.fecha DESC, m.id DESC'
    
    conn = get_db_connection()
    movimientos = conn.execute(query, params).fetchall()
    conn.close()
    
    return jsonify([dict(m) for m in movimientos])

@app.route('/api/validar', methods=['GET'])
def validar():
    return jsonify({"errores": []}) 

@app.route('/api/exportar-stock', methods=['GET'])
def exportar_stock():
    conn = get_db_connection()
    query = '''
        SELECT p.codigo, p.nombre, p.marca, p.modelo, p.stock_min,
               COALESCE(SUM(CASE WHEN m.tipo = 'INGRESO' THEN m.cantidad WHEN m.tipo = 'SALIDA' THEN -m.cantidad ELSE 0 END), 0) as cantidad
        FROM productos p LEFT JOIN movimientos m ON p.codigo = m.codigo GROUP BY p.codigo ORDER BY p.nombre
    '''
    productos = conn.execute(query).fetchall()
    conn.close()
    
    csv_data = "\uFEFFCódigo,Nombre,Marca,Modelo,Stock Mínimo,Stock Actual\n"
    for p in productos:
        csv_data += f'"{p["codigo"]}","{p["nombre"]}","{p["marca"]}","{p["modelo"]}",{p["stock_min"]},{p["cantidad"]}\n'
        
    return Response(csv_data, mimetype="text/csv", headers={"Content-disposition": "attachment; filename=inventario.csv"})

if __name__ == '__main__':
    app.run(debug=True, port=5000)