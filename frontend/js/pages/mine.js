import { fineList, loanList, reservationList } from "../lists.js";
import { pageHead } from "../ui.js";

export const myLoansPage = ({ user }) =>
  [pageHead("My loans", "What you have borrowed, and when it is due."),
    loanList(() => ({ user_id: user.id }))];

export const myFinesPage = ({ user }) =>
  [pageHead("My fines", "Pay fines at the library desk."), fineList(() => ({ user_id: user.id }))];

export const myReservationsPage = ({ user }) =>
  [pageHead("My reservations", "Collect a ready book at the desk within 24 hours."),
    reservationList(() => ({ user_id: user.id }))];
