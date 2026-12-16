import { fineList, loanList, reservationList } from "../lists.js";
import { h } from "../ui.js";

export const myLoansPage = ({ user }) =>
  [h("h1", {}, "My loans"), loanList(() => ({ user_id: user.id }))];

export const myFinesPage = ({ user }) =>
  [h("h1", {}, "My fines"), h("p", {}, "Pay fines at the library desk."), fineList(() => ({ user_id: user.id }))];

export const myReservationsPage = ({ user }) =>
  [h("h1", {}, "My reservations"), reservationList(() => ({ user_id: user.id }))];
