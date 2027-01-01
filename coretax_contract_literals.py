"""Shared domain literals named by the 2026-12-21 redundancy audit.

Recommendation 7 promoted the repeated source field, caption and warning
strings here so owners share one spelling without changing wire values.
"""

TAXPAYER_AGGREGATE_FIELD = 'TaxpayerAggregateIdentifier'
TAX_YEAR_OR_PART_LABEL = 'Tahun Pajak/Bagian Tahun Pajak'
PPH_UNDER_OVERPAYMENT_SECTION = 'F. PPh KURANG/LEBIH BAYAR'
TABLE_CAPTURE_BUDGET_WARNING = 'Table capture elapsed budget exceeded'
BALANCE_SHEET_SECTION = 'B. LAPORAN POSISI KEUANGAN'

INDUK_ACCOUNTING_METHOD_FIELD = (
    'HEADER', 'AccountingMethod', 'Metode Pembukuan/Pencatatan')
INDUK_ACCOUNTING_METHOD_CAPTIONS = {
    'BO001': 'Pencatatan',
    'BO002': 'Pembukuan Stelsel Kas',
    'BO003': 'Pembukuan Stelsel Akrual',
}
INDUK_V10_FIELD_CAPTIONS = {
    'TotalIncomeTaxOverseas': (
        '13. Apakah terdapat kredit pajak yang dibayarkan di luar negeri '
        'dan/atau dipotong/pungut oleh pihak lain?'),
    'TotalApprovalInstallment': (
        '17.b. Apakah terdapat Surat Keputusan Persetujuan Pengangsuran '
        'atau Penundaan Pembayaran Pajak?'),
    'TotalIncomeSubject': (
        '2. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang '
        'dikenakan PPh yang bersifat final? *'),
    'TotalIncomeExcluded': (
        '3. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang '
        'tidak termasuk objek pajak? *'),
    'TotalIncomeTaxDeduction': (
        '16. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan? *'),
    'UnderpaymentIncomeInAmended': (
        '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan'),
}
INDUK_UNPROJECTED_CAPTIONS = (
    '1. Sektor Usaha Laporan Keuangan pada Lampiran 1 *',
    '2. Apakah Laporan Keuangan diaudit oleh Akuntan Publik? *',
    'Tidak',
    'Ya',
    '2.a. Opini Auditor',
    '1.a. Apakah Wajib Pajak menerima atau memperoleh penghasilan dari usaha '
    'dengan peredaran bruto tertentu yang dikenakan PPh yang bersifat Final? *',
    '5. Apakah Wajib Pajak memperoleh Fasilitas Perpajakan Dalam Rangka '
    'Penanaman Modal berupa pengurangan penghasilan neto? *',
    '6. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan Penghasilan Bruto '
    'untuk Kegiatan Praktik Kerja, Pemagangan, dan/atau Pembelajaran Dalam '
    'Rangka Pembinaan dan Pengembangan Sumber daya Manusia Berbasis Kompetensi '
    'Tertentu? *',
    '8. Apakah terdapat kerugian fiskal yang dapat dikompensasikan? *',
    '10. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan Penghasilan Bruto '
    'untuk Kegiatan Penelitian dan Pengembangan Tertentu? *',
    '19.a. Lebih Bayar pada Angka 17.a. atau 18.b. mohon untuk: '
    '(pilih salah satu): *',
    'dikembalikan melalui pemeriksaan',
    'dikembalikan melalui Pengembalian Pendahuluan',
    'Pilih Rekening Bank',
    'Nomor Rekening',
    'Nama Bank',
    'Nama Pemilik Rekening',
    '20. Apakah Wajib Pajak merupakan Wajib Pajak tertentu yang harus '
    'menyampaikan Laporan Penghitungan Angsuran PPh Pasal 25? *',
    '21.a. Apakah terdapat transaksi yang dipengaruhi hubungan istimewa atau '
    'transaksi dengan pihak yang merupakan penduduk tax haven country?',
    '21.b. Apakah Wajib Pajak berkewajiban menyampaikan Dokumen Penentuan '
    'Harga Transfer? *',
    '21.c. Apakah terdapat penanaman modal pada perusahaan afiliasi? *',
    '21.d. Apakah Wajib Pajak memiliki utang dari pemilik modal atau perusahaan '
    'afiliasi, dan/atau piutang ke pemilik modal atau perusahaan afiliasi? *',
    '21.e. Apakah Wajib Pajak membebankan biaya penyusutan dan/atau amortisasi '
    'fiskal? *',
    '21.f. Apakah Wajib Pajak membebankan biaya entertainment, biaya promosi '
    'dan penjualan, penggantian atau imbalan dalam bentuk natura dan/atau '
    'kenikmatan, dan piutang yang nyata-nyata tidak dapat ditagih? *',
    '21.g. Apakah Wajib Pajak memperoleh fasilitas perpajakan dalam rangka '
    'penanaman modal di bidang-bidang usaha tertentu dan/atau daerah-daerah '
    'tertentu selain pengurangan penghasilan neto *',
    '21.h. Apakah Wajib Pajak memiliki sisa lebih yang digunakan untuk '
    'pembangunan dan pengadaan sarana dan prasarana? *',
    '21.i. Apakah Wajib Pajak menerima atau memperoleh penghasilan dividen '
    'dari luar negeri dan melaporkannya sebagai penghasilan yang tidak '
    'termasuk objek pajak? *',
    '21.j. Kelebihan PPh yang bersifat final atas penghasilan dari usaha '
    'dengan peredaran bruto tertentu yang dapat diajukan pengembalian pajak *',
    'a. 1. Laporan Keuangan/Laporan Keuangan yang Telah Diaudit*',
    'a. 2. Laporan Keuangan Konsolidasian untuk Wajib Pajak Grup',
    'b. Opini Audit',
    'c. Laporan Keuangan Konsolidasian untuk Bentuk Usaha Tetap',
    'd. Salinan Bukti Pembayaran atau Bukti Pemotongan sehubungan dengan '
    'Kredit Pajak Luar Negeri',
    'e. Bukti Jenis Penanaman Kembali dan Realisasi Penanaman kembali untuk '
    'Bentuk Usaha Tetap',
    'f. Surat Penghitungan Pengkreditan Pajak yang Telah Dibayar atau '
    'Dipotong/Dipungut atas Dividen yang Diterima dari Badan Usaha Luar Negeri '
    '(BULN) Nonbursa Terkendali Langsung, termasuk:',
    'f. 1. Laporan Keuangan BULN Nonbursa Terkendali Langsung',
    'f. 2. Salinan surat pemberitahuan tahunan PPh BULN Nonbursa Terkendali '
    'Langsung',
    'f. 3. Penghitungan atau Rincian Laba Setelah Pajak dalam 5 (lima) Tahun '
    'Terakhir BULN Nonbursa Terkendali Langsung',
    'f. 4 Bukti Pembayaran Pajak Penghasilan atau Bukti Pemotongan Pajak '
    'Penghasilan atas Dividen yang Diterima dari BULN Nonbursa Terkendali '
    'Langsung',
    'g. Bukti Pembayaran Zakat atau Sumbangan Keagamaan yang Sifatnya Wajib',
    'h. Laporan Wajib Pajak Dalam Rangka Pemenuhan Persyaratan Penurunan Tarif '
    'PPh Bagi Wajib Pajak Badan Dalam Negeri yang Berbentuk Perseroan Terbuka',
    'h. 1. Laporan Bulanan',
    'h.2. Laporan Kepemilikan Saham yang Memiliki Hubungan Istimewa',
    'i. Tanda Terima Elektronik Penyampaian Laporan per Negara '
    '(Country-by-Country Report)',
    'j. Dokumen lainnya',
    'Dengan menyadari sepenuhnya akan segala akibatnya termasuk sanksi-sanksi '
    'sesuai dengan ketentuan perundang-undangan yang berlaku, Saya menyatakan '
    'bahwa apa yang telah Saya beritahukan di atas adalah benar, lengkap, dan '
    'jelas.',
    'Penandatangan *',
    'Wajib Pajak',
    'Kuasa Wajib Pajak',
    'Tanda Tangan',
    'NPWP',
    'Nama',
    'Jabatan',
)
