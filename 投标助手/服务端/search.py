# -*- coding: utf-8 -*-
"""跨资料库、模板库、图片库的全局搜索。只用标准库（sqlite3、zipfile）。

能搜到什么：
  - 所有文件：文件名、所在文件夹、台账里的备注；
  - Word(.docx)、Excel(.xlsx)、PPT(.pptx)、文本(.txt .md .csv)：文件里的文字；
  - 图片、PDF、老版 .doc：只按文件名、文件夹和备注（读不出里面的字）。

做法：把每个文件的文字抽出来存进主机本地的一个索引文件；文件有增删改时按修改时间和大小增量更新。
搜索是“原文包含”匹配，不做分词，所以中文词、编号、型号都能原样搜到；多个词用空格隔开表示都要包含。
"""
import os, re, sqlite3, threading, time, zipfile
from xml.sax.saxutils import unescape

TEXT_EXT = ('.txt', '.md', '.csv')
IMAGE_EXT = ('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp')
MAX_TEXT = 3_000_000
REFRESH_EVERY = 20
PDF_PAGES, PDF_MAX_SIZE = 300, 300 * 1024 ** 2   # 进搜索的 PDF：最多读前 300 页；超过 300 MB 的只记文件名
OCR_LIBS = ('资料库', '模板库')                    # 只识别这两个库里的图片和扫描件；图片库里是照片，认出来的是乱码
OCR_EXT = ('.jpg', '.jpeg', '.png', '.tif', '.tiff', '.bmp', '.pdf')
OCR_PDF_PAGES = 20                               # 扫描的 PDF 每份只识别前这么多页
KINDS = ('正文可搜', '识别可搜', '等待识别', '仅文件名', '读取失败')
TABLE = ('(lib TEXT, path TEXT, name TEXT, size INTEGER, mtime REAL, kind TEXT, note TEXT, body TEXT, hay TEXT, PRIMARY KEY (lib, path))')
FORMAT = 2                                       # 索引格式版本。2：PDF 的文字也进索引


def hidden(name):
    return name.startswith(('.', '_', '~$')) or name.endswith(('.tmp', '.part'))


def _xml_text(xml, para, text):
    """按段落抽文字：para 是段落标签名，text 是文字标签名。"""
    out = []
    for p in re.findall(r'<%s[ >].*?</%s>' % (para, para), xml, re.S):
        s = ''.join(re.findall(r'<%s(?:\s[^>]*)?>([^<]*)</%s>' % (text, text), p)).strip()
        if s:
            out.append(s)
    return unescape('\n'.join(out))


def extract(path):
    """返回 (文字, 种类)。种类：正文可搜 / 仅文件名 / 读取失败。"""
    low = path.lower()
    try:
        if low.endswith('.docx'):
            with zipfile.ZipFile(path) as z:
                return _xml_text(z.read('word/document.xml').decode('utf-8', 'replace'), 'w:p', 'w:t')[:MAX_TEXT], '正文可搜'
        if low.endswith('.pptx'):
            with zipfile.ZipFile(path) as z:
                slides = sorted(n for n in z.namelist() if re.match(r'ppt/slides/slide\d+\.xml$', n))
                return '\n'.join(_xml_text(z.read(n).decode('utf-8', 'replace'), 'a:p', 'a:t') for n in slides)[:MAX_TEXT], '正文可搜'
        if low.endswith('.xlsx'):
            with zipfile.ZipFile(path) as z:
                if 'xl/sharedStrings.xml' not in z.namelist():
                    return '', '正文可搜'
                return _xml_text(z.read('xl/sharedStrings.xml').decode('utf-8', 'replace'), 'si', 't')[:MAX_TEXT], '正文可搜'
        if low.endswith('.pdf'):
            if os.path.getsize(path) > PDF_MAX_SIZE:
                return '', '仅文件名'
            import pdftext                      # 用到才加载，启动更快
            try:
                text = pdftext.extract(path, PDF_PAGES, MAX_TEXT)['text']
            except pdftext.PdfError:            # 损坏或要密码：仍然能按文件名和备注找到
                return '', '仅文件名'
            return (text, '正文可搜') if text.strip() else ('', '仅文件名')     # 扫描件没有文字层
        if low.endswith(TEXT_EXT):
            with open(path, 'rb') as f:
                raw = f.read(MAX_TEXT)
            for enc in ('utf-8-sig', 'gb18030'):
                try:
                    return raw.decode(enc), '正文可搜'
                except UnicodeDecodeError:
                    pass
            return raw.decode('utf-8', 'replace'), '正文可搜'
    except (OSError, KeyError, zipfile.BadZipFile, ValueError):
        return '', '读取失败'
    return '', '仅文件名'


class Index:
    def __init__(self, db_path, roots, notes=lambda lib: {}, ocr=None, background=True):
        """roots：{库名: 文件夹}。notes(库名) 返回 {相对路径: {'note':..,'expires':..}}。
        ocr：文字识别模块（见 ocr.py）。给了它，资料库、模板库里的图片和扫描 PDF 会在后台排队识别，识别出的文字也能搜。"""
        self.db_path, self.roots, self.notes, self.ocr = db_path, roots, notes, ocr
        self.lock = threading.RLock()
        self.last = 0
        self.busy = False
        self.closed = False
        self._open()
        if ocr and background:
            threading.Thread(target=self._ocr_loop, daemon=True).start()

    def close(self):
        self.closed = True

    def _ocr_loop(self):
        while not self.closed:
            try:
                worked = self.ocr_step()
            except Exception:
                worked = False
            if not worked:
                time.sleep(5)

    def _ocr_ready(self):
        try:
            return bool(self.ocr and self.ocr.local_engine())
        except Exception:
            return False

    def ocr_pending(self):
        with self.lock:
            return self.db.execute("SELECT count(*) FROM files WHERE kind='等待识别'").fetchone()[0]

    def ocr_step(self):
        """识别排在最前面的一个文件。没有要识别的返回 False。识别在锁外面做，不耽误别人搜索。"""
        if not self._ocr_ready():
            return False
        with self.lock:
            row = self.db.execute("SELECT lib, path, size, mtime FROM files WHERE kind='等待识别' ORDER BY size LIMIT 1").fetchone()
        if not row:
            return False
        lib, rel, size, mtime = row
        full = os.path.join(self.roots.get(lib, ''), rel.replace('/', os.sep))
        text, gone = '', False
        try:
            st = os.stat(full)
            if st.st_size != size or abs(st.st_mtime - mtime) >= 1:
                gone = True                 # 文件刚被换过：等下一次更新时重新排队
            elif rel.lower().endswith('.pdf'):
                import pdftext
                r = pdftext.extract(full, PDF_PAGES, MAX_TEXT, ocr=self.ocr.recognize_pages, ocr_pages=OCR_PDF_PAGES)
                text = r['text'] if r['ocr'] else ''
            else:
                t = self.ocr.recognize_image(full)
                text = t if self.ocr.useful(t) else ''
        except OSError:
            gone = True
        except Exception:                   # 这个文件识别不了：记下来，不再反复试
            text = ''
        with self.lock:
            if gone:
                self.db.execute("DELETE FROM files WHERE lib=? AND path=? AND kind='等待识别'", (lib, rel))
            else:
                text = text[:MAX_TEXT]
                note = (self.db.execute('SELECT note FROM files WHERE lib=? AND path=?', (lib, rel)).fetchone() or [''])[0]
                self.db.execute('INSERT OR REPLACE INTO ocr VALUES (?,?,?,?,?)', (lib, rel, size, mtime, text))
                self.db.execute("UPDATE files SET kind=?, body=?, hay=? WHERE lib=? AND path=? AND size=? AND kind='等待识别'",
                                ('识别可搜' if text else '仅文件名', text, self._hay(rel, note, text), lib, rel, size))
            self.db.commit()
        return True

    def _open(self):
        try:
            self.db = sqlite3.connect(self.db_path, check_same_thread=False)
            self.db.execute('CREATE TABLE IF NOT EXISTS files ' + TABLE)
            self.db.execute('CREATE TABLE IF NOT EXISTS ocr (lib TEXT, path TEXT, size INTEGER, mtime REAL, body TEXT, PRIMARY KEY (lib, path))')   # 识别结果另存一份：重建索引时不用再识别一遍
            self.db.execute('SELECT count(*) FROM files').fetchone()
            if self.db.execute('PRAGMA user_version').fetchone()[0] < FORMAT:   # 旧版本建的索引里 PDF 只有文件名：删掉这些行，下次更新时重读
                self.db.execute("DELETE FROM files WHERE lower(path) LIKE '%.pdf'")
                self.db.execute('PRAGMA user_version = %d' % FORMAT)
                self.db.commit()
        except sqlite3.DatabaseError:   # 索引文件坏了：它只是缓存，删掉重建
            try:
                self.db.close()
            except Exception:
                pass
            os.remove(self.db_path)
            self.db = sqlite3.connect(self.db_path, check_same_thread=False)
            self.db.execute('PRAGMA user_version = %d' % FORMAT)
            self.db.execute('CREATE TABLE files ' + TABLE)
            self.db.execute('CREATE TABLE ocr (lib TEXT, path TEXT, size INTEGER, mtime REAL, body TEXT, PRIMARY KEY (lib, path))')

    @staticmethod
    def _hay(rel, note, body):
        return ('%s\n%s\n%s' % (rel, note, body)).lower()

    def refresh(self, force=False):
        """对照磁盘增量更新。返回本次新读、删除的文件数。"""
        with self.lock:
            if not force and time.time() - self.last < REFRESH_EVERY:
                return 0, 0
            self.busy = True
            try:
                added = removed = 0
                ocr_on = self._ocr_ready()
                for lib, root in self.roots.items():
                    if not os.path.isdir(root):   # 盘没连上时不动已有索引，等它回来
                        continue
                    notes = self.notes(lib)
                    known = {r[0]: r[1:] for r in self.db.execute('SELECT path, size, mtime, note FROM files WHERE lib=?', (lib,))}
                    seen = set()
                    for base, dirs, files in os.walk(root):
                        dirs[:] = [d for d in dirs if not hidden(d)]
                        for n in files:
                            if hidden(n):
                                continue
                            full = os.path.join(base, n)
                            rel = os.path.relpath(full, root).replace(os.sep, '/')
                            try:
                                st = os.stat(full)
                            except OSError:
                                continue
                            seen.add(rel)
                            note = notes.get(rel, {}).get('note', '')
                            old = known.get(rel)
                            if old and old[0] == st.st_size and abs(old[1] - st.st_mtime) < 1:
                                if old[2] != note:
                                    body = self.db.execute('SELECT body FROM files WHERE lib=? AND path=?', (lib, rel)).fetchone()[0]
                                    self.db.execute('UPDATE files SET note=?, hay=? WHERE lib=? AND path=?', (note, self._hay(rel, note, body), lib, rel))
                                continue
                            body, kind = extract(full)
                            if kind == '仅文件名' and lib in OCR_LIBS and n.lower().endswith(OCR_EXT) and st.st_size <= PDF_MAX_SIZE:
                                done = self.db.execute('SELECT body FROM ocr WHERE lib=? AND path=? AND size=? AND abs(mtime-?)<1', (lib, rel, st.st_size, st.st_mtime)).fetchone()
                                if done:                # 以前识别过，文件没变：直接用
                                    body, kind = (done[0], '识别可搜') if done[0] else ('', '仅文件名')
                                elif ocr_on:
                                    kind = '等待识别'
                            self.db.execute('INSERT OR REPLACE INTO files VALUES (?,?,?,?,?,?,?,?,?)',
                                            (lib, rel, n, st.st_size, st.st_mtime, kind, note, body, self._hay(rel, note, body)))
                            added += 1
                    for rel in set(known) - seen:
                        self.db.execute('DELETE FROM files WHERE lib=? AND path=?', (lib, rel))
                        removed += 1
                    self.db.execute('DELETE FROM ocr WHERE lib=? AND path NOT IN (SELECT path FROM files WHERE lib=?)', (lib, lib))
                    if ocr_on and lib in OCR_LIBS:      # 识别引擎是后来才装上的：以前只记了文件名的图片和扫描件补排队
                        self.db.execute("UPDATE files SET kind='等待识别' WHERE lib=? AND kind='仅文件名' AND size<=? AND (%s)"
                                        " AND NOT EXISTS (SELECT 1 FROM ocr o WHERE o.lib=files.lib AND o.path=files.path AND o.size=files.size)"
                                        % ' OR '.join("lower(path) LIKE '%%%s'" % e for e in OCR_EXT), (lib, PDF_MAX_SIZE))
                    self.db.commit()
                self.last = time.time()
                return added, removed
            finally:
                self.busy = False

    def rebuild(self):
        with self.lock:
            self.db.execute('DELETE FROM files')
            self.db.commit()
            return self.refresh(force=True)

    def status(self):
        with self.lock:
            rows = self.db.execute('SELECT lib, kind, count(*) FROM files GROUP BY lib, kind').fetchall()
        out = {lib: dict({k: 0 for k in KINDS}, total=0, online=os.path.isdir(root)) for lib, root in self.roots.items()}
        for lib, kind, n in rows:
            if lib in out:
                out[lib][kind] = n
                out[lib]['total'] += n
        return {'libs': out, 'updated': time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(self.last)) if self.last else ''}

    def search(self, q, lib=None, limit=80):
        terms = [t.lower() for t in q.split() if t][:8]
        if not terms:
            return []
        self.refresh()
        sql = 'SELECT lib, path, name, size, mtime, kind, note, body FROM files WHERE ' + ' AND '.join(['instr(hay, ?) > 0'] * len(terms))
        args = list(terms)
        if lib:
            sql += ' AND lib=?'
            args.append(lib)
        with self.lock:
            rows = self.db.execute(sql, args).fetchall()
        out = []
        for lib_, path, name, size, mtime, kind, note, body in rows:
            low_name, low_path, low_note, low_body = name.lower(), path.lower(), note.lower(), body.lower()
            where = ['文件名' if any(t in low_name for t in terms) else '', '文件夹' if any(t in low_path and t not in low_name for t in terms) else '',
                     '备注' if any(t in low_note for t in terms) else '', ('识别出的文字' if kind == '识别可搜' else '正文') if any(t in low_body for t in terms) else '']
            hits = sum(low_body.count(t) for t in terms)
            score = (all(t in low_name for t in terms) * 1000 + any(t in low_name for t in terms) * 300
                     + any(t in low_note for t in terms) * 200 + min(hits, 99))
            snippets, used = [], []
            for t in terms:   # 每个词给一段上下文，尽量落在不同的位置
                i = low_body.find(t)
                while i >= 0 and len(snippets) < 3:
                    if all(abs(i - u) > 80 for u in used):
                        a, b = max(0, i - 36), min(len(body), i + len(t) + 60)
                        snippets.append(('…' if a else '') + body[a:b].replace('\n', ' ') + ('…' if b < len(body) else ''))
                        used.append(i)
                        break
                    i = low_body.find(t, i + 1)
            out.append({'lib': lib_, 'path': path, 'name': name, 'size': size, 'kind': kind, 'note': note,
                        'mtime': time.strftime('%Y-%m-%d %H:%M', time.localtime(mtime)), 'where': [w for w in where if w],
                        'hits': hits, 'snippets': snippets, 'image': name.lower().endswith(IMAGE_EXT), '_score': score})
        out.sort(key=lambda r: (-r['_score'], r['lib'], r['path']))
        for r in out:
            del r['_score']
        return out[:limit]
