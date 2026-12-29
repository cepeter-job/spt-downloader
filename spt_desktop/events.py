"""Count-based progress never certifies a partial export as complete."""
from . import diagnostics
from .event_messages import DEFAULT_DETAIL_FALLBACK_CODE, DETAIL_FALLBACK_CODES, MESSAGES
from .ui_state import ATTACHMENT_LABELS, ATTACHMENT_MODES, MASA_GRID_LABELS


class Progress:
    def __init__(self,job_id,emit):
        self.job_id,self.emit = job_id,emit
        self.percent = 0
        self.terminal = False

    def _send(self,stage,percent,message,**values):
        if self.terminal:
            raise RuntimeError('Job already finished')
        # Progres hanya mengukur tahap pekerjaan; 100% dicadangkan untuk terminal COMPLETE.
        self.percent = max(self.percent,min(99,int(percent)))
        diagnostics.record('progress', level='DEBUG', job_id=self.job_id, stage=stage,
                           percent=self.percent, **{k:v for k,v in values.items() if k in diagnostics.COUNTERS})
        self.emit({'job_id':self.job_id,'type':'progress','stage':stage,
                   'percent':self.percent,'message':message,**values})

    @staticmethod
    def _fraction(done,total,empty=0):
        if not isinstance(done,int) or not isinstance(total,int) or not 0 <= done <= total:
            raise ValueError('Invalid progress denominator')
        return done/total if total else empty

    def authenticated(self):
        self._send('authentication',5,'Sesi Coretax siap.')

    def inventory(self,done,total,scanned):
        self._send('inventory',5+15*self._fraction(done,total),'Membaca daftar SPT…',
                   processed=done,total=total,scanned=scanned)

    def details(self,done,total,verified):
        if not 0 <= verified <= done: raise ValueError('Invalid verified count')
        self._send('details',20+55*self._fraction(done,total,empty=1),
                   f'SPT diproses {done}/{total}; terverifikasi {verified}.',
                   processed=done,total=total,verified=verified)

    def detail_fallback(self,done,total,verified,reason=None):
        if not 0 <= verified <= done: raise ValueError('Invalid verified count')
        code = (DETAIL_FALLBACK_CODES.get(reason, DEFAULT_DETAIL_FALLBACK_CODE)
                if isinstance(reason, str) else DEFAULT_DETAIL_FALLBACK_CODE)
        message = MESSAGES[code].fallback.format(
            processed=done, total=total, verified=verified)
        self._send('details',20+55*self._fraction(done,total,empty=1),
                   message, processed=done,total=total,verified=verified)

    def mpn_scope(self):
        self._send('mpn', 5, 'Memeriksa NPWP sebelum membaca MPN…')

    def mpn(self,done,total,qualified):
        if type(qualified) is not int or qualified < 0:
            raise ValueError('Invalid MPN qualified count')
        self._send('mpn',75+15*self._fraction(done,total),
                   f'MPN: induk dibaca {done}/{total}; pembayaran terpilih {qualified}.',
                   processed=done,total=total,verified=qualified)

    def faktur(self, done, total):
        self._send('faktur', 5 + 85 * self._fraction(done, total),
                   f'Detail faktur: {done}/{total} pencarian masa dan peran selesai.',
                   processed=done, total=total)

    def kkp_ews(self, done, total, verified):
        if type(verified) is not int or not 0 <= verified <= done:
            raise ValueError('Invalid verified count')
        self._send('kkp_ews', 5 + 90 * self._fraction(done, total),
                   f'KKP EWS terverifikasi {verified}/{total}.',
                   processed=done, total=total, verified=verified)

    def kkp_ews_upload(self, done, total, verified):
        if type(verified) is not int or not 0 <= verified <= done:
            raise ValueError('Invalid uploaded count')
        self._send('kkp_ews_upload', 5 + 90 * self._fraction(done, total),
                   f'KKP EWS terunggah {verified}/{total}.',
                   processed=done, total=total, verified=verified)

    def attachment(self, label, done, total, verified=None, *, mode=None):
        if (not isinstance(label, str) or label not in ATTACHMENT_LABELS
                or type(done) is not int or done < 0
                or (total is not None and (type(total) is not int or total < done))
                or (verified is not None and (type(verified) is not int or verified < 0
                                            or (total is not None and verified > total)
                                            or verified > done))):
            raise ValueError('Invalid attachment progress')
        if mode is not None and (not isinstance(mode, str) or mode not in ATTACHMENT_MODES):
            raise ValueError('Invalid attachment mode')
        values = {'attachment': label, 'attachment_done': done,
                  'attachment_mode': mode} if mode is not None else {'attachment': label, 'attachment_done': done}
        if total is not None:
            values['attachment_total'] = total
        if verified is not None:
            values['attachment_verified'] = verified
        subject = f'Grid Masa {label}' if label in MASA_GRID_LABELS else f'Lampiran {label}'
        message = (f'{subject}: {done}/{total}.' if total is not None
                   else f'{subject}: {done} halaman; total belum diketahui.')
        self._send('details', self.percent, message, **values)

    def faktur_publishing(self):
        self._send('publish', 99, 'Menyimpan CSV detail faktur ke Downloads…')

    def exported(self):
        self._send('export',95,'Workbook telah diekspor dan diverifikasi.')

    def publishing(self):
        self._send('publish',99,'Menyimpan workbook ke Downloads…')

    def finished(self,complete,output,status=None,message=None,*,message_code=None,
                 verified=None,total=None):
        if self.terminal: raise RuntimeError('Job already finished')
        if complete and not output: raise ValueError('COMPLETE requires verified output')
        counts = {}
        if verified is not None or total is not None:
            if (type(verified) is not int or type(total) is not int
                    or not 0 <= verified <= total):
                raise ValueError('Invalid terminal upload counts')
            counts = {'verified': verified, 'total': total}
        self.terminal = True
        status = status or ('COMPLETE' if complete else 'PARTIAL')
        diagnostics.record('operation.finished', job_id=self.job_id, status=status, stage='finished')
        self.emit({'job_id':self.job_id,'type':'terminal','stage':'finished',
                   'percent':100 if complete else min(self.percent,99),
                   'status':status,'output':str(output) if output else None,
                   'message':message or ('Selesai; hasil terverifikasi.' if complete else 'PARTIAL: periksa Audit workbook.'),
                   **({'message_code': message_code} if message_code is not None else {}),
                   **counts})
