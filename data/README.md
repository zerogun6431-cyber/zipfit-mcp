rooms.json: 집핏 매물 스냅샷(494개). 서버는 이 파일이 있으면 웹 API 대신 이 파일만 쓴다.
만들기: pip install openpyxl && python tools/convert_db.py <매물 DB.xlsx>  (번호는 엑셀 행 순서 L001, L002, …)
형식: {"rooms": [ /api/rooms?ids=... 응답의 rooms 항목과 같은 객체들 ]}
엑셀 원본은 출처 링크·중개사 연락처가 있어 저장소에 넣지 않는다.
