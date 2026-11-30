export class ApiError extends Error {
  status: number;
  detail: string | null;
  retryAfter: number | null;
  constructor(status: number, detail: string | null, retryAfter: number | null) {
    super(detail ?? `HTTP ${status}`);
    this.status = status;
    this.detail = detail;
    this.retryAfter = retryAfter;
  }
}

/** Turn any thrown value into a short Vietnamese message for the user. */
export function friendlyError(e: unknown, what = "yêu cầu"): string {
  if (e instanceof ApiError) {
    if (e.status === 422) return "Thông tin nhập chưa hợp lệ. Vui lòng kiểm tra lại các ô rồi thử lại.";
    if (e.status === 404) return `Không tìm thấy dữ liệu cho ${what} này.`;
    if (e.status === 429) {
      if (e.detail) return e.detail;
      return e.retryAfter
        ? `Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau ${e.retryAfter} giây.`
        : "Bạn gửi yêu cầu quá nhanh. Vui lòng thử lại sau ít phút.";
    }
    if (e.status >= 500) return "Máy chủ đang gặp sự cố. Vui lòng thử lại sau.";
    return `Không thực hiện được ${what} (lỗi ${e.status}).`;
  }
  if (e instanceof TypeError) return "Không kết nối được máy chủ. Hãy kiểm tra mạng rồi thử lại.";
  return "Đã có lỗi xảy ra. Vui lòng thử lại.";
}
