import { useState } from 'react';
import FinancialChart from '../components/FinancialChart';

const currency = new Intl.NumberFormat('vi-VN', { style: 'currency', currency: 'VND' });
const dateInVietnam = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Ho_Chi_Minh' });
const periods = [
  { key: 'inflow', label: 'Tiền vào', color: '#059669' },
  { key: 'outflow', label: 'Tiền ra', color: '#d97706' },
];
const expenseCategories = ['Nhập cây giống', 'Chậu và giá thể', 'Đóng gói', 'Vận chuyển', 'Chăm sóc cây'];
const sampleAmounts = [
  [1950, 420], [2440, 860], [2350, 320], [1860, 535], [3260, 1040],
  [4120, 880], [3980, 510], [2450, 1640], [2220, 430], [2720, 760],
  [3210, 650], [3100, 1290], [4580, 1180], [4620, 960], [2180, 540],
  [2640, 2450], [3230, 710], [3170, 1230], [3520, 720], [5030, 1750],
  [4860, 920], [2670, 850], [2970, 910], [3540, 1350], [3280, 2040],
  [4120, 1150], [5380, 960], [5640, 1700], [3240, 780], [4090, 1210],
];

function buildSampleRows() {
  const now = Date.now();
  return sampleAmounts.map(([received, spent], index) => {
    const date = new Date(now - (sampleAmounts.length - index - 1) * 86_400_000);
    const [year, month, day] = dateInVietnam.format(date).split('-');
    return {
      label: `${day}/${month}/${year}`,
      axisLabel: `${day}/${month}`,
      inflow: received * 1000,
      outflow: spent * 1000,
      balance: (received - spent) * 1000,
      expense: expenseCategories[index % expenseCategories.length],
    };
  });
}

export default function CashFlowDashboard() {
  const [sampleRows] = useState(buildSampleRows);
  const [range, setRange] = useState(7);
  const rows = sampleRows.slice(-range);
  const inflow = rows.reduce((sum, row) => sum + row.inflow, 0);
  const outflow = rows.reduce((sum, row) => sum + row.outflow, 0);
  const cards = [
    { label: 'Tổng tiền vào', amount: inflow, icon: 'south_west', color: 'bg-emerald-50 text-emerald-700' },
    { label: 'Tổng tiền ra', amount: outflow, icon: 'north_east', color: 'bg-amber-50 text-amber-700' },
    { label: 'Dòng tiền ròng', amount: inflow - outflow, icon: 'account_balance_wallet', color: 'bg-indigo-50 text-indigo-700' },
  ];
  const recentTransactions = rows.slice(-4).reverse().flatMap((row) => [
    { date: row.label, name: 'Thu bán chậu cây', amount: row.inflow },
    { date: row.label, name: row.expense, amount: -row.outflow },
  ]);

  return (
    <section aria-labelledby="cash-flow-heading" className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-4 rounded-3xl border border-emerald-100 bg-white p-5 sm:p-6">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 id="cash-flow-heading" className="text-lg font-extrabold text-gray-900">Tổng quan dòng tiền</h2>
            <span className="rounded-full bg-amber-100 px-2.5 py-1 text-[11px] font-bold text-amber-900">Dữ liệu mẫu</span>
          </div>
          <p className="mt-1 text-sm text-gray-600">Các khoản thu chi minh họa cho buổi demo.</p>
        </div>
        <div role="group" aria-label="Khoảng thời gian dòng tiền" className="inline-flex gap-1 rounded-xl bg-gray-100 p-1">
          {[7, 30].map((days) => (
            <button key={days} type="button" aria-pressed={range === days} onClick={() => setRange(days)}
              className={`rounded-lg px-3 py-2 text-xs font-bold ${range === days ? 'bg-emerald-800 text-white' : 'text-gray-600 hover:bg-white'}`}>
              {days} ngày
            </button>
          ))}
        </div>
      </header>

      <div className="grid gap-4 sm:grid-cols-3">
        {cards.map(({ label, amount, icon, color }) => (
          <div key={label} className="min-w-0 rounded-2xl border border-gray-100 bg-white p-4 shadow-xs">
            <div className="flex items-center gap-2 text-sm font-bold text-gray-600">
              <span aria-hidden="true" className={`material-symbols-outlined rounded-lg p-1.5 text-xl ${color}`}>{icon}</span>
              {label}
            </div>
            <p className="mt-2 text-xl font-extrabold tabular-nums text-gray-950">{currency.format(amount)}</p>
          </div>
        ))}
      </div>

      <div className="min-w-0 space-y-3 rounded-3xl border border-gray-100 bg-white p-4 shadow-xs sm:p-6">
        <h3 className="text-sm font-extrabold text-gray-900">Tiền vào và tiền ra theo ngày</h3>
        <FinancialChart key={range} rows={rows} bars={periods} balanceKey="balance" />
      </div>

      <div className="min-w-0 space-y-3 rounded-3xl border border-gray-100 bg-white p-4 shadow-xs sm:p-6">
        <h3 className="text-sm font-extrabold text-gray-900">Giao dịch mẫu gần đây</h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-80 text-left text-sm">
            <thead className="text-xs text-gray-600">
              <tr className="border-b border-gray-200">
                <th scope="col" className="py-2 pr-3">Ngày</th>
                <th scope="col" className="py-2 pr-3">Nội dung</th>
                <th scope="col" className="py-2 text-right">Số tiền</th>
              </tr>
            </thead>
            <tbody>
              {recentTransactions.map(({ date, name, amount }) => (
                <tr key={`${date}-${name}`} className="border-b border-gray-100 last:border-0">
                  <td className="whitespace-nowrap py-2 pr-3 text-gray-600">{date}</td>
                  <td className="py-2 pr-3 text-gray-800">{name}</td>
                  <td className={`whitespace-nowrap py-2 text-right font-semibold tabular-nums ${amount > 0 ? 'text-emerald-700' : 'text-amber-800'}`}>
                    {amount > 0 ? '+' : '−'}{currency.format(Math.abs(amount))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
