"""Quản lý tài khoản từ dòng lệnh trên gpu3.
  guidelet-oj admin list
  guidelet-oj admin promote <tên>     # nâng tài khoản có sẵn lên ADMIN
  guidelet-oj admin demote <tên>
  guidelet-oj admin create <tên>      # tạo tài khoản ADMIN mới, hỏi mật khẩu (không hiện)
Mật khẩu không bao giờ được in ra hay ghi vào log."""

import getpass
import sys
import time

from . import db
from .auth import _hash


def main(argv):
    db.init_db()
    if len(argv) < 2 or argv[0] != "admin" or argv[1] not in ("list", "promote", "demote", "create"):
        print(__doc__)
        return 2
    cmd, name = argv[1], (argv[2] if len(argv) > 2 else None)
    with db.SessionLocal() as s:
        if cmd == "list":
            for u in s.query(db.User).order_by(db.User.created_at):
                print(
                    f"{u.username:20} {u.role:6} {'hoạt động' if u.active else 'bị khoá'}  {time.strftime('%Y-%m-%d', time.localtime(u.created_at))}"
                )
            return 0
        if not name:
            print("thiếu tên tài khoản")
            return 2
        u = (
            s.query(db.User).filter(db.func.lower(db.User.username) == name.lower()).first()
            if hasattr(db, "func")
            else s.query(db.User).filter_by(username=name).first()
        )
        if cmd == "create":
            if u:
                print("tên này đã có; dùng promote")
                return 1
            pw = getpass.getpass("Mật khẩu (ít nhất 8 ký tự): ")
            if len(pw) < 8 or pw != getpass.getpass("Nhập lại: "):
                print("mật khẩu không khớp hoặc quá ngắn")
                return 1
            s.add(db.User(username=name, display_name=name, password_hash=_hash(pw), role="ADMIN"))
        else:
            if not u:
                print("không có tài khoản này")
                return 1
            u.role = "ADMIN" if cmd == "promote" else "USER"
        s.add(db.AuditLog(actor_id="cli", actor="cli@gpu3", action=f"user.{cmd}", target=name, detail={}))
        s.commit()
        print(f"xong: {name} -> {'ADMIN' if cmd != 'demote' else 'USER'}")
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
