import mysql.connector
from datetime import date

def connect_to_db():
    return mysql.connector.connect(
        host="localhost",
        user="root",
        password="sreejaakella@3012",
        database="python_project"
    )


def get_basic_info(cursor):
    queries = {
        "Total Suppliers": "SELECT COUNT(*) AS count FROM suppliers",
        
        "Total Products": "SELECT COUNT(*) AS count FROM products",
        
        "Total Categories Dealing": "SELECT COUNT(DISTINCT category) AS count FROM products",
        
        "Total Sale Value (Last 3 Months)": """
        SELECT ROUND(SUM(ABS(se.change_quantity) * p.price), 2) AS total_sale
        FROM stock_entries se
        JOIN products p ON se.product_id = p.product_id
        WHERE se.change_type = 'Sale'
        AND se.entry_date >= DATE_SUB(CURDATE(), INTERVAL 3 MONTH)
        """,
        
        "Total Restock Value (Last 3 Months)": """
        SELECT ROUND(SUM(se.change_quantity * p.price), 2) AS total_restock
        FROM stock_entries se
        JOIN products p ON se.product_id = p.product_id
        WHERE se.change_type = 'Restock'
        AND se.entry_date >= DATE_SUB(CURDATE(), INTERVAL 3 MONTH)
        """,
        
        "Below Reorder & No Pending Reorders": """
        SELECT COUNT(*) AS below_reorder
        FROM products p
        WHERE p.stock_quantity < p.reorder_level
        AND p.product_id NOT IN (
        SELECT DISTINCT product_id FROM reorders WHERE status IN ('Pending', 'Ordered'))
        """
    }
    
    result = {}
    for label, query in queries.items():
        cursor.execute(query)
        row = cursor.fetchone()
        result[label] = list(row.values())[0]
    
    return result


def get_additional_tables(cursor):
    queries = {
        "Suppliers Contact Details": "SELECT supplier_name, contact_name, email, phone FROM suppliers",
        
        "Products with Supplier and Stock": """
            SELECT 
                p.product_name,
                s.supplier_name,
                p.stock_quantity,
                p.reorder_level
            FROM products p
            JOIN suppliers s ON p.supplier_id = s.supplier_id
            ORDER BY p.product_name ASC
        """,
        
        "Products Needing Reorder": """
            SELECT product_name, stock_quantity, reorder_level
            FROM products
            WHERE stock_quantity <= reorder_level
        """
    }
    
    tables = {}
    for label, query in queries.items():
        cursor.execute(query)
        tables[label] = cursor.fetchall()
    
    return tables


def get_categories(cursor):
    cursor.execute("select Distinct category from products order by category asc")
    rows = cursor.fetchall()
    return [row["category"] for row in rows]


def get_suppliers(cursor):
    cursor.execute("select supplier_id, supplier_name from suppliers order by supplier_name asc")
    return cursor.fetchall()


def add_new_manual_id(cursor, db, p_name, p_category, p_price, p_stock, p_reorder, p_supplier):
    """Add new product without using stored procedure"""
    # Get next product ID
    cursor.execute("SELECT COALESCE(MAX(product_id), 0) + 1 as next_id FROM products")
    new_product_id = cursor.fetchone()['next_id']
    
    # Insert product
    insert_query = """
        INSERT INTO products (
            product_id, product_name, category, price, 
            stock_quantity, reorder_level, supplier_id
        ) VALUES (%s, %s, %s, %s, %s, %s, %s)
    """
    cursor.execute(insert_query, (
        new_product_id, p_name, p_category, p_price, 
        p_stock, p_reorder, p_supplier
    ))
    
    # Insert into history if table exists
    try:
        history_query = """
            INSERT INTO product_inventory_history (
                product_id, record_date, stock_quantity, 
                change_type, change_quantity, remarks
            ) VALUES (%s, %s, %s, %s, %s, %s)
        """
        cursor.execute(history_query, (
            new_product_id, date.today(), p_stock,
            'Initial Stock', p_stock, 'Product added to inventory'
        ))
    except:
        # History table doesn't exist, just continue
        pass
    
    db.commit()
    return new_product_id


def get_all_products(cursor):
    cursor.execute("select product_id, product_name from products order by product_name")
    return cursor.fetchall()


def get_product_history(cursor, product_id):
    """Get product history, handle missing table gracefully"""
    try:
        query = "select * from product_inventory_history where product_id = %s order by record_date Desc"
        cursor.execute(query, (product_id,))
        return cursor.fetchall()
    except:
        # If history table doesn't exist, return stock entries instead
        try:
            query = """
                SELECT 
                    se.entry_date as record_date,
                    se.change_type,
                    se.change_quantity,
                    p.stock_quantity
                FROM stock_entries se
                JOIN products p ON se.product_id = p.product_id
                WHERE se.product_id = %s
                ORDER BY se.entry_date DESC
            """
            cursor.execute(query, (product_id,))
            return cursor.fetchall()
        except:
            return []


def place_reorder(cursor, db, product_id, reorder_quantity):
    """Place reorder without stored procedure"""
    # Get next reorder ID
    cursor.execute("SELECT COALESCE(MAX(reorder_id), 0) + 1 as next_id FROM reorders")
    next_id = cursor.fetchone()['next_id']
    
    # Insert reorder
    query = """
        INSERT INTO reorders (reorder_id, product_id, reorder_quantity, reorder_date, status)
        VALUES (%s, %s, %s, CURDATE(), 'Ordered')
    """
    cursor.execute(query, (next_id, product_id, reorder_quantity))
    db.commit()


def get_pending_reorders(cursor):
    cursor.execute("""
        SELECT r.reorder_id, p.product_name
        FROM reorders r 
        JOIN products p ON r.product_id = p.product_id
        WHERE r.status IN ('Ordered', 'Pending')
    """)
    return cursor.fetchall()


def mark_reorder_as_received(cursor, db, reorder_id):
    """Mark reorder as received without stored procedure"""
    # Get reorder details
    cursor.execute("SELECT product_id, reorder_quantity FROM reorders WHERE reorder_id = %s", (reorder_id,))
    reorder = cursor.fetchone()
    
    if reorder:
        product_id = reorder['product_id']
        reorder_qty = reorder['reorder_quantity']
        
        # Update reorder status
        cursor.execute("""
            UPDATE reorders 
            SET status = 'Received', received_date = CURDATE()
            WHERE reorder_id = %s
        """, (reorder_id,))
        
        # Update product stock
        cursor.execute("""
            UPDATE products 
            SET stock_quantity = stock_quantity + %s
            WHERE product_id = %s
        """, (reorder_qty, product_id))
        
        # Record in stock_entries
        cursor.execute("""
            INSERT INTO stock_entries (product_id, change_type, change_quantity, entry_date, reference_id)
            VALUES (%s, 'Restock', %s, CURDATE(), %s)
        """, (product_id, reorder_qty, reorder_id))
        
        db.commit()