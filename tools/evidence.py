"""Local document lookup and web-backed claim investigations."""
from tools import research
from tools.documents import extract


def unpack(uploads: list[dict]) -> dict[str, str]:
    documents = {}
    for item in uploads:
        name = item['name']
        if name in documents:
            raise ValueError('Document names must be unique.')
        documents[name] = extract(name, item['data'])
    return documents


def document(documents, name: str, offset: int = 0, query: str = ''):
    text = documents[name]
    if type(offset) is not int or not 0 <= offset < len(text) or not isinstance(query, str):
        raise ValueError('Invalid offset or query')
    if query:
        match = text.lower().find(query.lower(), offset)
        if match < 0:
            raise ValueError('Not found')
        offset = max(offset, match - 200)
    return {'source': name, 'content': f'Offset {offset} of {len(text)}:\n{text[offset:offset+2800]}'}


def investigate(claim: str, *, counter: bool):
    if not isinstance(claim, str) or not claim.strip():
        raise ValueError('Expected a claim')
    purpose = 'contradictory evidence limitations criticism' if counter else 'primary evidence data fact check'
    result = research.search(f'{claim} {purpose}')
    if result['content'] == 'No search results found.':
        raise ValueError('No evidence found')
    return result
