import os, sqlite3, base64, json
from contextlib import contextmanager, asynccontextmanager
from typing import Annotated
from fastapi import FastAPI, HTTPException, Query, Path, Response
from pydantic import BaseModel, Field, StringConstraints, ConfigDict

MAX = 2**63-1
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Category = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
class Product(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: Name
    category: Category
    price: int = Field(strict=True, ge=0, le=MAX)

@contextmanager
def db():
    conn = sqlite3.connect(os.getenv('CATALOG_DB', 'catalog.db'), timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with conn:
            yield conn
    finally:
        conn.close()

@asynccontextmanager
async def lifespan(app):
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
            category TEXT NOT NULL, price INTEGER NOT NULL CHECK(price >= 0));
            CREATE INDEX IF NOT EXISTS idx_price ON products(price,id);
            CREATE INDEX IF NOT EXISTS idx_category_price ON products(category,price,id);''')
    yield

app = FastAPI(lifespan=lifespan)
ID = Annotated[int, Path(gt=0, le=MAX)]

def get(c, id):
    row = c.execute('SELECT * FROM products WHERE id=?', (id,)).fetchone()
    if row is None:
        raise HTTPException(404, 'Product not found')
    return dict(row)

@app.post('/products', status_code=201)
def create(product: Product):
    with db() as c:
        cur = c.execute('INSERT INTO products(name,category,price) VALUES (?,?,?)', (product.name,product.category,product.price))
        return get(c, cur.lastrowid)

@app.get('/products/{id}')
def retrieve(id: ID):
    with db() as c:
        return get(c,id)

@app.put('/products/{id}')
def update(id: ID, product: Product):
    with db() as c:
        cur = c.execute('UPDATE products SET name=?,category=?,price=? WHERE id=?', (product.name,product.category,product.price,id))
        if not cur.rowcount:
            raise HTTPException(404,'Product not found')
        return get(c,id)

@app.delete('/products/{id}', status_code=204)
def delete(id: ID):
    with db() as c:
        if not c.execute('DELETE FROM products WHERE id=?',(id,)).rowcount:
            raise HTTPException(404,'Product not found')
    return Response(status_code=204)

@app.get('/products')
def list_products(category: Annotated[Category | None, Query()] = None,
                  min_price: int | None = Query(None, ge=0, le=MAX),
                  max_price: int | None = Query(None, ge=0, le=MAX),
                  limit: int = Query(50, ge=1, le=100),
                  cursor: str | None = Query(None, max_length=2048)):
    if min_price is not None and max_price is not None and min_price > max_price:
        raise HTTPException(422,'min_price must not exceed max_price')
    filters = [category,min_price,max_price]
    clauses, args = [], []
    for field, value in zip(('category = ?', 'price >= ?', 'price <= ?'), filters):
        if value is not None:
            clauses.append(field); args.append(value)
    if cursor is not None:
        try:
            p,i,f = json.loads(base64.b64decode(cursor, altchars=b'-_', validate=True))
            if type(p) is not int or type(i) is not int or not 0 <= p <= MAX or not 0 < i <= MAX or f != filters:
                raise ValueError()
        except (ValueError, TypeError, UnicodeError):
            raise HTTPException(422,'Invalid cursor or changed filters')
        clauses.append('(price,id) > (?,?)'); args.extend((p,i))
    sql = 'SELECT * FROM products' + (' WHERE ' + ' AND '.join(clauses) if clauses else '') + ' ORDER BY price,id LIMIT ?'
    with db() as c:
        rows = [dict(r) for r in c.execute(sql, (*args,limit+1))]
    items = rows[:limit]
    next_cursor = None
    if len(rows)>limit:
        last = items[-1]
        next_cursor = base64.urlsafe_b64encode(json.dumps([last['price'],last['id'],filters]).encode()).decode()
    return {'items':items,'next_cursor':next_cursor}
