import asyncio
from app.graph.neo4j_client import neo4j_client

async def main():
    await neo4j_client.connect()
    records = await neo4j_client.execute_read(
        "MATCH (n)-[r]-(m) WHERE toLower(n.name) CONTAINS 'taiwan' RETURN n.name, type(r), m.name"
    )
    for r in records:
        print(r)
    await neo4j_client.close()

if __name__ == "__main__":
    asyncio.run(main())
